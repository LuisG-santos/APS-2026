"""Cria um laboratorio kind separado, sem ler .env ou Secrets do cluster atual."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess

ROOT = Path(__file__).resolve().parents[2]
NOME = 'aps-etapa5'
CONTEXTO = 'kind-' + NOME
KUBECONFIG = ROOT / '.local/etapa5/kubeconfig'
IMAGENS = ['aps-migrate:etapa3-v5', 'aps-alagamento:etapa5-v0', 'aps-alagamento:etapa5-v1',
           'aps-qualidade-ar:etapa4-v2', 'aps-transito:etapa4-v2', 'aps-worker:etapa3-v5.1']

def run(args, entrada=None, timeout=600, capturar=False):
    r = subprocess.run(args, input=entrada, text=True, capture_output=capturar, timeout=timeout)
    if r.returncode:
        # Entrada pode conter credenciais geradas; nunca imprimir stdin/JSON de Secret.
        raise RuntimeError('Comando falhou: ' + ' '.join(map(str,args[:8])))
    return r.stdout if capturar else ''

def kube(*args, **kwargs):
    return run(['kubectl','--kubeconfig',str(KUBECONFIG),'--context',CONTEXTO,*args],**kwargs)

def aplicar(objeto):
    kube('apply','-f','-',entrada=json.dumps(objeto))

def adaptar(objeto):
    """Modifica somente copias em memoria dos manifestos publicos."""
    if objeto['kind'] in ('Deployment','StatefulSet','Job'):
        spec=objeto['spec']['template']['spec']
        api=objeto['metadata']['name'].startswith('api-')
        spec['nodeSelector']={'aps-papel':'api' if api else 'apoio'}
        if not api:
            spec['tolerations']=[{'key':'node-role.kubernetes.io/control-plane','operator':'Exists','effect':'NoSchedule'}]
        else:
            spec['topologySpreadConstraints']=[{'maxSkew':1,'topologyKey':'kubernetes.io/hostname',
                'whenUnsatisfiable':'ScheduleAnyway','labelSelector':objeto['spec']['selector']}]
            objeto['spec']['replicas']=2
        if objeto['metadata']['name']=='api-alagamento':
            c=spec['containers'][0];c['image']='aps-alagamento:etapa5-v0'
            c['env']=[e for e in c.get('env',[]) if e['name']!='APP_VERSION']
    return objeto


def objetos_json(texto):
    # kubectl create -o json em YAML multidocumento pode emitir JSONs concatenados.
    decoder=json.JSONDecoder()
    while texto.strip():
        texto=texto.lstrip();obj,fim=decoder.raw_decode(texto)
        yield from obj.get('items',[obj])
        texto=texto[fim:]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--kind',default='kind');a=p.parse_args()
    os.chdir(ROOT);KUBECONFIG.parent.mkdir(parents=True,exist_ok=True)
    clusters=run([a.kind,'get','clusters'],capturar=True).split()
    if NOME not in clusters:
        run([a.kind,'create','cluster','--name',NOME,'--kubeconfig',str(KUBECONFIG),
             '--config','infra/etapa5/kind.yaml','--wait','180s'])
    elif not KUBECONFIG.exists():
        run([a.kind,'export','kubeconfig','--name',NOME,'--kubeconfig',str(KUBECONFIG)])
    KUBECONFIG.chmod(0o600)
    for versao in ('etapa5-v0','etapa5-v1'):
        run(['docker','build','-f','infra/etapa5/Dockerfile.versao','--build-arg','VERSAO='+versao,
             '-t','aps-alagamento:'+versao,'.'])
    run([a.kind,'load','docker-image','--name',NOME,*IMAGENS])
    # Namespace e credenciais pertencem exclusivamente ao novo laboratorio.
    ns=json.loads(kube('get','namespace','aps','--ignore-not-found','-o','json',capturar=True) or '{}')
    if ns and ns['metadata'].get('labels',{}).get('aps-etapa5')!='laboratorio':
        raise RuntimeError('Namespace aps existente nao pertence a este laboratorio.')
    aplicar({'apiVersion':'v1','kind':'Namespace','metadata':{'name':'aps','labels':{'aps-etapa5':'laboratorio'}}})
    for nome in ('aps-db','aps-fila'):
        if kube('get','secret',nome,'-n','aps','--ignore-not-found','-o','name',capturar=True).strip():continue
        senha=secrets.token_hex(24)
        dados={'POSTGRES_USER':'aps','POSTGRES_PASSWORD':senha,
               'DATABASE_URL':f'postgresql://aps:{senha}@banco:5432/aps?connection_limit=5&pool_timeout=3&connect_timeout=2'} if nome=='aps-db' else {
               'RABBITMQ_DEFAULT_USER':'aps','RABBITMQ_DEFAULT_PASS':senha,'RABBITMQ_URL':f'amqp://aps:{senha}@fila:5672'}
        aplicar({'apiVersion':'v1','kind':'Secret','metadata':{'name':nome,'namespace':'aps'},'type':'Opaque','stringData':dados})
    # Lista explicita: jamais aplicar k8s/ inteiro nem abrir os *.local.yaml.
    for arquivo in ['01-configmap.yaml','03-banco.yaml','04-migrations.yaml','05-api-alagamento.yaml',
                    '06-api-qualidade-ar.yaml','07-api-transito.yaml','08-gateway.yaml','09-autoscaling.yaml',
                    '10-metrics-server-local.yaml','11-cache.yaml','12-fila.yaml','13-worker-alertas.yaml']:
        texto=kube('create','--dry-run=client','-f','k8s/'+arquivo,'-o','json',capturar=True)
        for obj in objetos_json(texto):aplicar(adaptar(obj))
    aplicar({'apiVersion':'policy/v1','kind':'PodDisruptionBudget','metadata':{'name':'alagamento','namespace':'aps'},
             'spec':{'minAvailable':1,'selector':{'matchLabels':{'app':'api-alagamento'}}}})
    for app in ['api-alagamento','api-qualidade-ar','api-transito','aps-gateway','cache','worker-alertas']:
        kube('rollout','status','deployment/'+app,'-n','aps','--timeout=300s')
    kube('rollout','status','deployment/metrics-server','-n','kube-system','--timeout=180s')
    print('Laboratorio pronto: contexto',CONTEXTO,'; Ingress http://localhost:30081')
    print('Kubeconfig exclusivo em .local/etapa5/kubeconfig; contexto global preservado.')

if __name__=='__main__':main()
