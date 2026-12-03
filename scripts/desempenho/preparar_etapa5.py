"""Prepara um laboratorio da versao corrigida, separado dos clusters historicos."""
import argparse
import copy
import json
import os
from pathlib import Path
import secrets
import subprocess
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
NOME = 'aps-corrigida'
CONTEXTO = 'kind-' + NOME
KUBECONFIG = ROOT / '.local/experimentos-corrigidos/kubeconfig'
BASE_URL = 'http://localhost:30082'
VERSOES = ['experimentos-v0', 'experimentos-v1']
IMAGENS = ['aps-migrate:app06-v1', 'aps-alagamento:app06-v1', 'aps-qualidade-ar:app06-v1',
           'aps-transito:app06-v1', 'aps-worker:app06-v1', 'aps-cliente:app05-v1'] + ['aps-alagamento:'+v for v in VERSOES]
LABEL = {'aps-experimentos': 'corrigida-app08'}
DOMINIOS = [('alagamento','ALAGAMENTO'),('qualidade_ar','QUALIDADE_AR'),('transito','TRANSITO'),('alertas','ALERTAS')]


def run(args, entrada=None, timeout=600, capturar=False):
    r = subprocess.run(args, input=entrada, text=True, capture_output=capturar, timeout=timeout)
    if r.returncode:
        raise RuntimeError('Comando falhou: ' + ' '.join(map(str,args[:8])))
    return r.stdout if capturar else ''


def kube(*args, **kwargs):
    return run(['kubectl','--kubeconfig',str(KUBECONFIG),'--context',CONTEXTO,*args],**kwargs)


def aplicar(objeto):
    kube('apply','-f','-',entrada=json.dumps(objeto),capturar=True)


def adaptar(objeto):
    """Somente copias em memoria; os manifestos e volumes originais ficam intactos."""
    objeto = copy.deepcopy(objeto)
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
            c=spec['containers'][0];c['image']='aps-alagamento:'+VERSOES[0]
            c['env']=[e for e in c.get('env',[]) if e['name']!='APP_VERSION']
    return objeto


def objetos_json(texto):
    decoder=json.JSONDecoder()
    while texto.strip():
        texto=texto.lstrip();obj,fim=decoder.raw_decode(texto)
        yield from obj.get('items',[obj]);texto=texto[fim:]


def secrets_novos():
    def secret(nome,dados):
        return {'apiVersion':'v1','kind':'Secret','metadata':{'name':nome,'namespace':'aps'},'type':'Opaque','stringData':dados}
    def url(user,pw,schema):
        return 'postgresql://'+user+':'+quote(pw,safe='')+'@banco:5432/aps?schema='+schema+'&connection_limit=5&pool_timeout=3&connect_timeout=2'
    admin,migracao,fila=(secrets.token_hex(24) for _ in range(3))
    provisionar={'ADMIN_DATABASE_URL':url('postgres',admin,'public'),'MIGRATION_DB_PASSWORD':migracao}
    resultado=[secret('aps-db',{'POSTGRES_USER':'postgres','POSTGRES_PASSWORD':admin}),
               secret('aps-fila',{'RABBITMQ_DEFAULT_USER':'aps','RABBITMQ_DEFAULT_PASS':fila,'RABBITMQ_URL':'amqp://aps:'+fila+'@fila:5672?heartbeat=5'})]
    for schema,chave in DOMINIOS:
        pw=secrets.token_hex(24);provisionar[chave+'_DB_PASSWORD']=pw
        resultado.append(secret('aps-db-'+schema.replace('_','-'),{'DATABASE_URL':url('aps_'+schema,pw,schema)}))
    resultado.append(secret('aps-db-migracao',{'MIGRATION_DATABASE_URL_'+chave:url('aps_migracao',migracao,schema) for schema,chave in DOMINIOS}))
    resultado.append(secret('aps-lab-provisionamento',provisionar))
    return resultado


def job_provisionar():
    return adaptar({'apiVersion':'batch/v1','kind':'Job','metadata':{'name':'aps-provisionar-app08-v1','namespace':'aps'},
        'spec':{'backoffLimit':2,'activeDeadlineSeconds':180,'template':{'spec':{
            'restartPolicy':'Never','automountServiceAccountToken':False,'containers':[{
                'name':'provisionar','image':'aps-migrate:app06-v1','imagePullPolicy':'IfNotPresent',
                'command':['node','scripts/banco/isolamento.mjs','provisionar','--manutencao-confirmada'],
                'envFrom':[{'secretRef':{'name':'aps-lab-provisionamento'}}],
                'resources':{'requests':{'cpu':'100m','memory':'128Mi'},'limits':{'cpu':'500m','memory':'512Mi'}},
                'securityContext':{'runAsNonRoot':True,'runAsUser':1000,'allowPrivilegeEscalation':False,'capabilities':{'drop':['ALL']}}}]}}}})


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--kind',default='kind');a=p.parse_args(argv)
    os.chdir(ROOT);KUBECONFIG.parent.mkdir(parents=True,exist_ok=True)
    clusters=run([a.kind,'get','clusters'],capturar=True).split()
    if NOME not in clusters:
        run([a.kind,'create','cluster','--name',NOME,'--kubeconfig',str(KUBECONFIG),
             '--config','infra/experimentos/kind.yaml','--wait','180s'])
    elif not KUBECONFIG.exists():
        run([a.kind,'export','kubeconfig','--name',NOME,'--kubeconfig',str(KUBECONFIG)])
    KUBECONFIG.chmod(0o600)
    ns=json.loads(kube('get','namespace','aps','--ignore-not-found','-o','json',capturar=True) or '{}')
    if ns and any(ns['metadata'].get('labels',{}).get(k)!=v for k,v in LABEL.items()):
        raise RuntimeError('Namespace existente nao pertence ao laboratorio corrigido; nao alterar dados historicos.')
    aplicar({'apiVersion':'v1','kind':'Namespace','metadata':{'name':'aps','labels':LABEL}})
    # Consultar apenas nomes; nunca ler valores de Secrets existentes.
    nomes=['aps-db','aps-fila','aps-db-alagamento','aps-db-qualidade-ar','aps-db-transito','aps-db-alertas','aps-db-migracao','aps-lab-provisionamento']
    existentes=[nome for nome in nomes if kube('get','secret',nome,'-n','aps','--ignore-not-found','-o','name',capturar=True).strip()]
    if existentes and len(existentes)!=len(nomes):raise RuntimeError('Conjunto parcial de Secrets; revisar sem regenerar senhas ou descartar volumes.')
    if not existentes:
        for obj in secrets_novos():aplicar(obj)
    builds=[('aps-migrate:app06-v1','api-alagamento-inundacao/Dockerfile','migrate'),
            ('aps-alagamento:app06-v1','api-alagamento-inundacao/Dockerfile','runtime'),
            ('aps-qualidade-ar:app06-v1','api-qualidade-do-ar/Dockerfile','runtime'),
            ('aps-transito:app06-v1','api-transito-e-transporte/Dockerfile','runtime'),
            ('aps-worker:app06-v1','api-alagamento-inundacao/Dockerfile','worker'),
            ('aps-cliente:app05-v1','cliente-web/Dockerfile','runtime')]
    for tag,dockerfile,target in builds:run(['docker','build','-f',dockerfile,'--target',target,'-t',tag,'.'])
    for versao in VERSOES:
        run(['docker','build','-f','infra/experimentos/Dockerfile.versao','--build-arg','VERSAO='+versao,'-t','aps-alagamento:'+versao,'.'])
    run([a.kind,'load','docker-image','--name',NOME,*IMAGENS])
    def arquivo(nome):
        texto=kube('create','--dry-run=client','-f','k8s/'+nome,'-o','json',capturar=True)
        for obj in objetos_json(texto):aplicar(adaptar(obj))
    arquivo('01-configmap.yaml');arquivo('03-banco.yaml')
    kube('rollout','status','statefulset/banco','-n','aps','--timeout=300s')
    aplicar(job_provisionar())
    kube('wait','-n','aps','--for=condition=complete','job/aps-provisionar-app08-v1','--timeout=180s')
    arquivo('04-migrations.yaml')
    kube('wait','-n','aps','--for=condition=complete','job/aps-migrate-app06-v1','--timeout=600s')
    for nome in ['05-api-alagamento.yaml','06-api-qualidade-ar.yaml','07-api-transito.yaml','08-gateway.yaml',
                 '09-autoscaling.yaml','10-metrics-server-local.yaml','11-cache.yaml','12-fila.yaml','13-worker-alertas.yaml','14-cliente-web.yaml']:arquivo(nome)
    aplicar({'apiVersion':'policy/v1','kind':'PodDisruptionBudget','metadata':{'name':'alagamento','namespace':'aps'},
             'spec':{'minAvailable':1,'selector':{'matchLabels':{'app':'api-alagamento'}}}})
    for app in ['api-alagamento','api-qualidade-ar','api-transito','aps-gateway','cache','worker-alertas','cliente-web']:
        kube('rollout','status','deployment/'+app,'-n','aps','--timeout=300s')
    kube('rollout','status','deployment/metrics-server','-n','kube-system','--timeout=180s')
    print('Laboratorio corrigido pronto:',CONTEXTO,BASE_URL,'; kubeconfig exclusivo:',KUBECONFIG)
    print('Nenhum cluster historico ou contexto global foi alterado. Volumes proprios permanecem no laboratorio.')

if __name__=='__main__':main()
