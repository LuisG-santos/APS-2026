"""Etapa 5: experimentos no laboratorio kind, com evidencias e restauracao em finally."""
import argparse
import copy
import csv
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone

import carga
from preparar_etapa5 import KUBECONFIG, CONTEXTO

ROOT=Path(__file__).resolve().parents[2]
APP='api-alagamento'


def agora():return datetime.now(timezone.utc).isoformat()
def salvar(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
def origem_orquestrador(metadata):
    # Python 3.9/macOS pode ter epoch diferente de perf_counter por processo.
    # Calibra UMA vez pelo UTC comum; depois todas as esperas usam monotônico local.
    inicio=datetime.fromisoformat(metadata['inicio_carga_utc'].replace('Z','+00:00'))
    decorrido=(datetime.now(timezone.utc)-inicio).total_seconds()
    return time.perf_counter()-decorrido

def verificar_continuidade(inicio_utc,inicio_monotonico):
    diferenca=abs((time.time()-inicio_utc)-(time.perf_counter()-inicio_monotonico))
    if diferenca>1:
        raise RuntimeError('Relogios divergiram mais de 1 s; possivel suspensao. Carga interrompida; repetir este cenario com o Mac acordado.')
def sanear_pod(p):
    return {'nome':p['metadata']['name'],'uid':p['metadata']['uid'],'node':p['spec'].get('nodeName'),
            'apagando':p['metadata'].get('deletionTimestamp'),'fase':p.get('status',{}).get('phase'),
            'pronto':any(c['type']=='Ready' and c['status']=='True' for c in p.get('status',{}).get('conditions',[])),
            'imagens':[c['image'] for c in p['spec']['containers']],
            'restarts':sum(c.get('restartCount',0) for c in p.get('status',{}).get('containerStatuses',[]))}


class Laboratorio:
    def __init__(self,args):
        self.args=args;self.parar=threading.Event();self.filho=None;self.no_drenado=None
        self.pasta=Path(args.saida) if args.saida else ROOT/'evidencias/desempenho'/('etapa5-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
        self.pasta.mkdir(parents=True,exist_ok=False)
        self.cmd=['kubectl','--kubeconfig',str(KUBECONFIG),'--context',CONTEXTO,'--request-timeout=10s']
        self.lock=threading.Lock();self.resultados=[];self.campanha={'inicio_utc':agora(),'contexto':CONTEXTO,'base_url':args.base_url,
            'config':vars(args),'resultados':self.resultados,'falhas_restauracao':[]}
        self.original=None;self.hpa=None

    def kube(self,*args,entrada=None,timeout=40):
        with self.lock:
            with (self.pasta/'comandos.jsonl').open('a') as f:
                f.write(json.dumps({'hora_utc':agora(),'comando':self.cmd+list(args)})+'\n')
        r=subprocess.run(self.cmd+list(args),input=entrada,text=True,capture_output=True,timeout=timeout)
        if r.returncode:raise RuntimeError('kubectl '+ ' '.join(args[:4])+' falhou: '+r.stderr[-400:])
        return r.stdout

    def get(self,kind,nome=''):
        return json.loads(self.kube('get',kind,*([nome] if nome else []),'-n','aps','-o','json'))

    def patch(self,d):self.kube('patch','deployment',APP,'-n','aps','--type=merge','-p',json.dumps(d))

    def evento(self,pasta,nome,**dados):
        d={'hora_utc':agora(),'monotonico_s':time.perf_counter(),'evento':nome,**dados}
        with self.lock:
            with (pasta/'eventos.jsonl').open('a') as f:f.write(json.dumps(d,ensure_ascii=False)+'\n')
        print(agora(),pasta.name,nome,flush=True)

    def esperar(self,fn,segundos=180):
        fim=time.perf_counter()+segundos
        while time.perf_counter()<fim:
            if self.parar.is_set():raise InterruptedError()
            r=fn()
            if r:return r
            self.parar.wait(1)
        raise RuntimeError('Prazo de espera excedido')

    def pronto(self):
        def check():
            d=self.get('deployment',APP);s=d.get('status',{});n=d['spec'].get('replicas',1)
            return s.get('observedGeneration',0)>=d['metadata']['generation'] and all(s.get(k,0)==n for k in ('replicas','readyReplicas','updatedReplicas','availableReplicas'))
        self.esperar(check)

    def replicas(self,n):
        self.kube('scale','deployment/'+APP,'--replicas='+str(n),'-n','aps');self.pronto()

    def pods(self):
        return [sanear_pod(p) for p in self.get('pods')['items'] if p['metadata'].get('labels',{}).get('app')==APP]

    def preflight(self):
        ns=self.get('namespace','aps')
        if ns['metadata'].get('labels',{}).get('aps-etapa5')!='laboratorio':raise RuntimeError('Namespace nao e o laboratorio da Etapa 5')
        nodes=self.get('nodes')['items'];workers=[n for n in nodes if n['metadata'].get('labels',{}).get('aps-papel')=='api']
        if len(workers)<2 or any(n['spec'].get('unschedulable') or not any(c['type']=='Ready' and c['status']=='True' for c in n['status']['conditions']) for n in workers):
            raise RuntimeError('Drenagem exige dois workers prontos e agendaveis')
        self.original=self.get('deployment',APP)
        hpas=self.get('hpa')['items'];self.hpa=next((h for h in hpas if h['metadata']['name']==APP),None)
        salvar(self.pasta/'ambiente.json',{'hora_utc':agora(),'nodes':[{'nome':n['metadata']['name'],'capacidade':n['status']['capacity'],'papel':n['metadata'].get('labels',{}).get('aps-papel')} for n in nodes],
            'deployment':{'replicas':self.original['spec']['replicas'],'imagem':self.original['spec']['template']['spec']['containers'][0]['image'],
                          'resources':self.original['spec']['template']['spec']['containers'][0]['resources'],'strategy':self.original['spec']['strategy']},
            'notas':'Cluster kind separado; mesmo host/VM da Etapa 4, mas topologia e banco diferentes. Comparacoes diretas usam a base de 1 replica deste laboratorio.'})
        self.kube('delete','hpa',APP,'-n','aps','--ignore-not-found')

    def aguardar_folga(self):
        # A condicao vale para este experimento, sem exigir HPA ausente nas outras APIs.
        inicio=time.perf_counter();inicio_utc=time.time();desde=None
        while time.perf_counter()-inicio<180:
            verificar_continuidade(inicio_utc,inicio)
            if self.parar.is_set():raise InterruptedError()
            try:
                recursos=carga.consultar_recursos(CONTEXTO,'aps')
                alvo=[r for r in recursos if any(r['pod'].startswith(a+'-') for a in [APP,'banco','aps-gateway'])]
                if not alvo or any(r['erro'] or r['cpu_m']=='' or float(r['cpu_m'])>100 for r in alvo):desde=None
                else:
                    cliente=carga.ClienteHTTP(self.args.base_url,2)
                    try:
                        status,b=cliente.enviar('GET','/alagamento/health/ready')
                        if status!=200 or json.loads(b).get('status')!='ready':desde=None
                        elif desde is None:desde=time.perf_counter()
                    finally:cliente.fechar()
            except (RuntimeError,OSError,ValueError):desde=None
            if desde is not None and time.perf_counter()-desde>=15:return
            self.parar.wait(2)
        raise RuntimeError('Cluster nao recuperou antes do experimento')

    def observar(self,pasta,fim):
        with (pasta/'observacoes.jsonl').open('w') as f:
            while not fim.is_set():
                t=time.perf_counter()
                try:
                    d=self.get('deployment',APP);h=next((h for h in self.get('hpa')['items'] if h['metadata']['name']==APP),{})
                    eventos=self.get('events')['items']
                    ps=subprocess.run(['ps','-p',str(self.filho.pid),'-o','%cpu=,rss='],capture_output=True,text=True,timeout=3).stdout.split()
                    r={'hora_utc':agora(),'monotonico_s':time.perf_counter(),'desejadas':d['spec']['replicas'],
                       'atuais':d.get('status',{}).get('replicas',0),'prontas':d.get('status',{}).get('readyReplicas',0),
                       'pods':self.pods(),'hpa':h.get('status'),
                       'eventos_hpa':[{'hora':e.get('lastTimestamp') or e.get('eventTime'),'criado':e['metadata']['creationTimestamp'],
                           'mensagem':e.get('message'),'contagem':e.get('count'),'reason':e.get('reason')}
                           for e in eventos if e.get('involvedObject',{}).get('name')==APP and e.get('reason')=='SuccessfulRescale'],
                       'gerador_cpu_percentual_um_nucleo':float(ps[0]) if ps else None,'gerador_rss_mib':float(ps[1])/1024 if len(ps)>1 else None}
                except (RuntimeError,OSError,ValueError,subprocess.TimeoutExpired) as e:
                    r={'hora_utc':agora(),'monotonico_s':time.perf_counter(),'erro':str(e)}
                f.write(json.dumps(r,ensure_ascii=False)+'\n');f.flush();fim.wait(max(0,2-(time.perf_counter()-t)))

    def medir(self,nome,opcoes,acao=None,apos=20):
        self.aguardar_folga()
        pasta=self.pasta/nome
        args=[sys.executable,'scripts/desempenho/carga.py','--contexto',CONTEXTO,'--base-url',self.args.base_url,
              '--api','alagamento','--exigir-pod','--saida',str(pasta),'--nos','3',*opcoes]
        if (self.pasta/'preparacao/execucao.json').exists():args+=['--reutilizar-sensores',str(self.pasta/'preparacao/execucao.json')]
        print(agora(),'INICIO',nome,flush=True)
        with (self.pasta/(nome+'.log')).open('w') as log:
            self.filho=subprocess.Popen(args,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
            fim=threading.Event();monitor=None;executou=False;origem=None
            inicio_utc=time.time();inicio_mono=time.perf_counter()
            try:
                while self.filho.poll() is None:
                    verificar_continuidade(inicio_utc,inicio_mono)
                    if self.parar.is_set():self.filho.send_signal(signal.SIGINT)
                    try:m=json.loads((pasta/'execucao.json').read_text())
                    except (FileNotFoundError,ValueError):m={}
                    if 'inicio_monotonico_s' in m:
                        if monitor is None:
                            origem=origem_orquestrador(m)
                            monitor=threading.Thread(target=self.observar,args=(pasta,fim));monitor.start()
                            self.evento(pasta,'inicio_carga',origem_monotonico_s=origem,
                                        sincronizacao='UTC inicial comum; duracoes posteriores no monotônico local')
                        if acao and not executou and time.perf_counter()-origem>=apos:
                            executou=True;self.evento(pasta,'inicio_acao');acao(pasta);self.evento(pasta,'fim_acao')
                    time.sleep(.15)
                rc=self.filho.wait()
                if self.parar.is_set():raise InterruptedError()
                if not (pasta/'resumo.json').exists():raise RuntimeError('Coletor nao gerou resumo: '+nome)
                m=json.loads((pasta/'execucao.json').read_text())
                if m['status'] not in ('concluido','com_falhas'):raise RuntimeError('Coletor incompleto: '+nome+'/'+m['status'])
                if acao and not executou:raise RuntimeError('Carga terminou antes da acao')
                from analisar_etapa5 import conferir_relogios
                with (pasta/'serie-segundos.csv').open() as f:
                    relogios=conferir_relogios(m,list(csv.DictReader(f)))
                salvar(pasta/'relogios.json',relogios)
                self.resultados.append({'nome':nome,'codigo':rc,'status':m['status'],'cronologia_valida':relogios['valido']})
                salvar(self.pasta/'campanha.json',self.campanha)
                if not relogios['valido']:raise RuntimeError('Cenario '+nome+' com relogio invalido; repetir sem suspender o computador.')
            finally:
                if self.filho.poll() is None:self.filho.send_signal(signal.SIGINT);self.filho.wait(timeout=70)
                fim.set()
                if monitor:monitor.join(timeout=30)
                self.filho=None
        print(agora(),'FIM',nome,flush=True)
        return pasta

    def preparar(self):
        self.replicas(1)
        self.medir('preparacao',['-c','1','-d','3'])

    def manual(self):
        for n in [1,2,4,8]:
            self.manual_uma(n)

    def manual_uma(self,n):
        self.replicas(n)
        self.medir('manual-'+str(n),['-c',str(self.args.concorrencia),'-d',str(self.args.duracao)])

    def automatico(self):
        self.replicas(2)
        self.aguardar_folga()
        if not self.hpa:raise RuntimeError('HPA inicial ausente')
        h={'apiVersion':'autoscaling/v2','kind':'HorizontalPodAutoscaler','metadata':{'name':APP,'namespace':'aps'},'spec':self.hpa['spec']}
        salvar(self.pasta/'hpa-config.json',h)
        self.kube('apply','-f','-',entrada=json.dumps(h))
        try:
            self.medir('hpa',['--perfil','rampa','--rampa-inicio','1','--rampa-fim',str(self.args.concorrencia),
                       '--rampa-segundos','120','--patamar','120','--recuperacao','180'])
        finally:self.kube('delete','hpa',APP,'-n','aps','--ignore-not-found')

    def apagar(self,pasta):
        antes=[p for p in self.pods() if not p['apagando'] and p['pronto']];alvo=antes[0]
        self.evento(pasta,'pod_alvo',pod=alvo)
        self.kube('delete','pod',alvo['nome'],'-n','aps','--wait=false')
        uids={p['uid'] for p in antes}
        novo=self.esperar(lambda:next((p for p in self.pods() if p['uid'] not in uids and p['pronto'] and not p['apagando']),None),90)
        self.evento(pasta,'substituto_pronto',pod=novo)

    def drenar(self,pasta):
        antes=[p for p in self.pods() if not p['apagando'] and p['pronto']];no=antes[0]['node'];uids={p['uid'] for p in antes}
        if no not in ('aps-etapa5-worker','aps-etapa5-worker2'):raise RuntimeError('Recusado drenar no de apoio')
        self.no_drenado=no;self.evento(pasta,'node_alvo',node=no,pods=antes)
        try:
            out=self.kube('drain',no,'--ignore-daemonsets','--timeout=90s',timeout=100)
            (pasta/'drain.txt').write_text(out)
            novo=self.esperar(lambda:next((p for p in self.pods() if p['uid'] not in uids and p['pronto'] and p['node']!=no and not p['apagando']),None),90)
            self.evento(pasta,'substituto_pronto',pod=novo);self.pronto()
        finally:
            self.kube('uncordon',no);self.no_drenado=None;self.evento(pasta,'uncordon',node=no)

    def resiliencia(self):
        self.replicas(2)
        for nome,acao in [('pod-apagado',self.apagar),('node-drenado',self.drenar)]:
            self.medir(nome,['-c','2','-d','150'],acao)

    def trocar_imagem(self,pasta):
        self.kube('set','image','deployment/'+APP,'api=aps-alagamento:etapa5-v1','-n','aps')
        self.pronto();self.evento(pasta,'rollout_pronto')

    def desfazer(self,pasta):
        self.kube('rollout','undo','deployment/'+APP,'-n','aps');self.pronto()
        self.evento(pasta,'rollout_pronto')
        (pasta/'rollout-history.txt').write_text(self.kube('rollout','history','deployment/'+APP,'-n','aps'))

    def rolling(self):
        self.replicas(2)
        self.medir('rolling-update',['-c','2','-d',str(self.args.duracao_evento)],self.trocar_imagem)
        self.medir('rollout-undo',['-c','2','-d',str(self.args.duracao_evento)],self.desfazer)
        # Comparacao adicional do anexo; somente o hook muda, fora da janela medida.
        self.patch({'spec':{'template':{'spec':{'containers':[{**self.get('deployment',APP)['spec']['template']['spec']['containers'][0], 'lifecycle':{}}]}}}})
        self.pronto()
        self.medir('rolling-sem-prestop',['-c','2','-d',str(self.args.duracao_evento)],self.trocar_imagem)
        self.patch({'spec':{'template':self.original['spec']['template']}});self.pronto()

    def rolling_uma(self):
        self.patch({'spec':{'template':self.original['spec']['template']}});self.pronto();self.replicas(2)
        self.medir('rolling-update',['-c','2','-d',str(self.args.duracao_evento)],self.trocar_imagem)
        self.patch({'spec':{'template':self.original['spec']['template']}});self.pronto()

    def dados_cache(self):
        cliente=carga.ClienteHTTP(self.args.base_url)
        try:
            status,b=cliente.enviar('GET','/alagamento/get/sensores');dados=json.loads(b)
            if status!=200:raise RuntimeError('Consulta de sensores falhou')
            return {'quantidade':len(dados),'sha256':hashlib.sha256(json.dumps(sorted(dados,key=lambda s:s['id']),sort_keys=True).encode()).hexdigest()}
        finally:cliente.fechar()

    def cache(self):
        self.replicas(1);dados=self.dados_cache();salvar(self.pasta/'dataset-cache.json',dados)
        for modo in ['sem-cache','com-cache']:
            self.kube('set','env','deployment/'+APP,'REDIS_URL=' if modo=='sem-cache' else 'REDIS_URL-','-n','aps');self.pronto()
            if self.dados_cache()!=dados:raise RuntimeError('Dataset mudou na comparacao de cache')
            self.medir(modo,['--metodo','GET','-c',str(self.args.concorrencia),'-d',str(self.args.duracao)])
            if self.dados_cache()!=dados:raise RuntimeError('Dataset mudou durante a medicao de cache')

    def restaurar(self):
        operacoes=[]
        if self.no_drenado:operacoes.append(lambda:self.kube('uncordon',self.no_drenado))
        if self.original:
            operacoes.extend([lambda:self.kube('delete','hpa',APP,'-n','aps','--ignore-not-found'),
                lambda:self.patch({'spec':{'template':self.original['spec']['template'],'replicas':self.original['spec']['replicas']}}),self.pronto])
        if self.hpa:
            h={'apiVersion':'autoscaling/v2','kind':'HorizontalPodAutoscaler','metadata':{'name':APP,'namespace':'aps'},'spec':self.hpa['spec']}
            operacoes.append(lambda:self.kube('apply','-f','-',entrada=json.dumps(h)))
        for op in operacoes:
            try:op()
            except Exception as e:self.campanha['falhas_restauracao'].append(str(e))
        try:salvar(self.pasta/'estado-final.json',{'hora_utc':agora(),'pods':self.pods(),'hpa':next((h['spec'] for h in self.get('hpa')['items'] if h['metadata']['name']==APP),None)})
        except Exception as e:self.campanha['falhas_restauracao'].append(str(e))
        self.campanha['fim_utc']=agora();salvar(self.pasta/'campanha.json',self.campanha)

    def executar(self):
        def sinal(*_):
            self.parar.set()
            if self.filho and self.filho.poll() is None:self.filho.send_signal(signal.SIGINT)
        signal.signal(signal.SIGINT,sinal);signal.signal(signal.SIGTERM,sinal)
        os.environ['KUBECONFIG']=str(KUBECONFIG)
        if sys.platform=='darwin' and shutil.which('caffeinate'):
            # Assercao temporaria, encerrada automaticamente quando este PID termina.
            subprocess.Popen(['caffeinate','-i','-w',str(os.getpid())],stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.campanha['prevencao_suspensao']='caffeinate -i durante este processo; sem configuracao permanente'
        try:
            self.preflight();self.preparar()
            for nome in self.args.somente:
                if nome.startswith('manual-'):self.manual_uma(int(nome.split('-')[1]))
                elif nome=='rolling-update':self.rolling_uma()
                else:{'manual':self.manual,'hpa':self.automatico,'resiliencia':self.resiliencia,'rolling':self.rolling,'cache':self.cache}[nome]()
        except Exception as e:
            self.campanha['erro']=str(e);raise
        finally:
            # Restauracao deve prosseguir mesmo apos Ctrl+C.
            self.parar.clear();self.restaurar()
        return self.pasta


def argumentos(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--somente',nargs='+',choices=['manual','hpa','resiliencia','rolling','cache','manual-1','manual-2','manual-4','manual-8','rolling-update'],default=['manual','hpa','resiliencia','rolling','cache'])
    p.add_argument('--duracao',type=int,default=60,help='Duracao de cada escala manual e modo de cache; aquecimento descartado de 5 s na analise.')
    p.add_argument('--concorrencia',type=int,default=8,help='Mesma carga na escala manual e cache; resiliencia/rolling usam 2.')
    p.add_argument('--duracao-evento',type=int,default=120,help='Segundos de cada troca/undo; acao em 20 s.')
    p.add_argument('--base-url',default='http://localhost:30081')
    p.add_argument('--saida')
    a=p.parse_args(argv)
    if not 20<=a.duracao<=600 or not 2<=a.concorrencia<=64:p.error('Use 20-600 s e 2-64 trabalhadores.')
    if not 75<=a.duracao_evento<=300:p.error('Use 75-300 s por troca/undo.')
    if a.base_url not in ['http://localhost:30081','http://127.0.0.1:30081']:p.error('Somente o Ingress local do laboratorio na porta 30081.')
    return a

if __name__=='__main__':
    os.chdir(ROOT)
    print('Evidencias:',Laboratorio(argumentos()).executar())
