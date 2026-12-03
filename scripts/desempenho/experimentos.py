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
import uuid
import time
from datetime import datetime, timezone

import carga
from preparar_etapa5 import KUBECONFIG, CONTEXTO, BASE_URL, VERSOES, LABEL, NOME
from metadados import ambiente_host, protocolo, validar_substituicao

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
            'image_ids':[{'container':c['name'],'image_id':c.get('imageID')} for c in p.get('status',{}).get('containerStatuses',[])],
            'restarts':sum(c.get('restartCount',0) for c in p.get('status',{}).get('containerStatuses',[]))}


class Laboratorio:
    def __init__(self,args):
        self.args=args;self.parar=threading.Event();self.filho=None;self.no_drenado=None
        self.pasta=Path(args.saida) if args.saida else ROOT/'evidencias/desempenho'/('corrigida-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8])
        self.pasta.mkdir(parents=True,exist_ok=False)
        self.raiz=self.pasta;self.repeticao=0;self.tentativa=1;self.workers=[];self.lacunas_observacao=0
        self.cmd=['kubectl','--kubeconfig',str(KUBECONFIG),'--context',CONTEXTO,'--request-timeout=10s']
        self.lock=threading.Lock();self.resultados=[];self.campanha={'inicio_utc':agora(),'contexto':CONTEXTO,'base_url':args.base_url,
            'versao':4,'status':'preparando','config':vars(args),'protocolo':protocolo(args),'resultados':self.resultados,'repeticoes':[],'falhas_restauracao':[]}
        self.original=None;self.hpa=None
        self.dataset_origem=(Path(args.substitui).resolve().parent.parent/'preparacao/execucao.json') if args.substitui else None

    def kube(self,*args,entrada=None,timeout=40):
        with self.lock:
            with (self.raiz/'comandos.jsonl').open('a') as f:
                f.write(json.dumps({'hora_utc':agora(),'comando':self.cmd+list(args)})+'\n')
        r=subprocess.run(self.cmd+list(args),input=entrada,text=True,capture_output=True,timeout=timeout)
        if r.returncode:raise RuntimeError('kubectl '+ ' '.join(args[:4])+' falhou; detalhe protegido nao exportado')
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
        if any(ns['metadata'].get('labels',{}).get(k)!=v for k,v in LABEL.items()):raise RuntimeError('Namespace nao e o laboratorio da Etapa 5')
        nodes=self.get('nodes')['items'];workers=[n for n in nodes if n['metadata'].get('labels',{}).get('aps-papel')=='api']
        if len(workers)<2 or any(n['spec'].get('unschedulable') or not any(c['type']=='Ready' and c['status']=='True' for c in n['status']['conditions']) for n in workers):
            raise RuntimeError('Drenagem exige dois workers prontos e agendaveis')
        original=self.get('deployment',APP)
        if original['spec']['template']['spec']['containers'][0]['image']!='aps-alagamento:'+VERSOES[0]:
            raise RuntimeError('Imagem inicial divergente; preparar laboratorio corrigido antes da campanha')
        self.original=original;self.workers=[n['metadata']['name'] for n in workers]
        hpas=self.get('hpa')['items'];self.hpa=next((h for h in hpas if h['metadata']['name']==APP),None)
        salvar(self.pasta/'ambiente.json',{'hora_utc':agora(),'nodes':[{'nome':n['metadata']['name'],'capacidade':n['status']['capacity'],'node_info':n['status'].get('nodeInfo',{}),'papel':n['metadata'].get('labels',{}).get('aps-papel')} for n in nodes],
            'deployment':{'replicas':self.original['spec']['replicas'],'imagem':self.original['spec']['template']['spec']['containers'][0]['image'],
                          'resources':self.original['spec']['template']['spec']['containers'][0]['resources'],'strategy':self.original['spec']['strategy']},
            'proveniencia':ambiente_host(),
            'versao_kubernetes':json.loads(self.kube('version','-o','json')),
            'workloads':self.snapshot_workloads(),
            'notas':'Laboratorio corrigido independente dos clusters historicos. Nos kind compartilham o host/engine; nao somar capacidade como maquinas fisicas. Comparacoes usam base de uma replica deste laboratorio.'})
        self.kube('delete','hpa',APP,'-n','aps','--ignore-not-found')

    def snapshot_workloads(self):
        return [{'nome':w['metadata']['name'],'replicas':w['spec'].get('replicas'),
                 'containers':[{'nome':c['name'],'imagem':c['image'],'resources':c.get('resources'),
                                'probes':{k:c.get(k) for k in ['startupProbe','livenessProbe','readinessProbe']},
                                'app_version':next((e.get('value') for e in c.get('env',[]) if e['name']=='APP_VERSION'),None)}
                               for c in w['spec']['template']['spec']['containers']]}
                for w in self.get('deployment,statefulset')['items']]

    def aguardar_folga(self):
        args=carga.argumentos(['--api','alagamento','--base-url',self.args.base_url,
            '--contexto',CONTEXTO,'--kubeconfig',str(KUBECONFIG),
            '--estabilidade',str(self.args.estabilidade),'--recuperacao-timeout',str(self.args.recuperacao_timeout),
            '--cpu-recuperacao-max-m',str(self.args.cpu_recuperacao_max_m)])
        with (self.pasta/'recuperacao.csv').open('a',newline='') as f:
            wr=csv.DictWriter(f,fieldnames=['hora_utc','repeticao_seguinte','saudavel','estavel_s','cpu_max_m','erro'])
            if f.tell()==0:wr.writeheader()
            def registrar(linha):wr.writerow(linha);f.flush()
            return carga.aguardar_recuperacao(args,self.parar,
                lambda c,n,a:carga.consultar_kubernetes(c,n,a,kubeconfig=KUBECONFIG),
                lambda c,n:carga.consultar_recursos(c,n,kubeconfig=KUBECONFIG),self.repeticao,registrar)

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
                except (RuntimeError,OSError,ValueError,KeyError,TypeError,subprocess.TimeoutExpired) as e:
                    self.lacunas_observacao+=1
                    r={'hora_utc':agora(),'monotonico_s':time.perf_counter(),'erro':type(e).__name__+': coleta indisponivel'}
                f.write(json.dumps(r,ensure_ascii=False)+'\n');f.flush();fim.wait(max(0,2-(time.perf_counter()-t)))

    def medir(self,nome,opcoes,acao=None,apos=20):
        self.aguardar_folga()
        self.lacunas_observacao=0
        pasta=self.pasta/nome
        args=[sys.executable,'scripts/desempenho/carga.py','--contexto',CONTEXTO,'--base-url',self.args.base_url,
              '--api','alagamento','--exigir-pod','--saida',str(pasta),'--nos','3',
              '--kubeconfig',str(KUBECONFIG),'--semente',str(self.args.semente),*opcoes]
        cadastro=self.raiz/'preparacao/execucao.json'
        if cadastro.exists():args+=['--reutilizar-sensores',str(cadastro)]
        elif self.dataset_origem:args+=['--reutilizar-sensores',str(self.dataset_origem)]
        versoes=VERSOES if nome.startswith(('rolling','rollout')) else [next((e['value'] for e in self.get('deployment',APP)['spec']['template']['spec']['containers'][0].get('env',[]) if e['name']=='APP_VERSION'),VERSOES[0])]
        for v in versoes:args+=['--versao-esperada',v]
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
                fim.set()
                if monitor:
                    monitor.join(timeout=60)
                    if monitor.is_alive():self.lacunas_observacao+=1
                    else:monitor=None
                m=json.loads((pasta/'execucao.json').read_text())
                # Validar abaixo e preservar o registro de rodadas invalidas.
                if acao and not executou:raise RuntimeError('Carga terminou antes da acao')
                from analisar_etapa5 import conferir_relogios
                with (pasta/'serie-segundos.csv').open() as f:
                    relogios=conferir_relogios(m,list(csv.DictReader(f)))
                salvar(pasta/'relogios.json',relogios)
                motivos=[]
                if not relogios['valido']:motivos.append('relogio invalido')
                if self.lacunas_observacao or m.get('coleta',{}).get('lacunas'):motivos.append('lacuna de coleta')
                if m['status'] not in ('concluido','com_falhas'):motivos.append('coletor incompleto ou invalidado')
                resultado={'nome':nome,'pasta':str(pasta.relative_to(self.raiz)),'repeticao':self.repeticao,
                    'tentativa':self.tentativa,'codigo':rc,'status':m['status'],'cronologia_valida':relogios['valido'],
                    'valida':not motivos,'motivos_invalidacao':motivos,'versoes_esperadas':versoes}
                self.resultados.append(resultado)
                salvar(self.raiz/'campanha.json',self.campanha)
                if motivos:raise RuntimeError('Medicao invalida: '+nome+'; '+', '.join(motivos))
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

    def base(self):
        self.replicas(1)
        self.medir('base',['--perfil','base','--repeticoes','1','--escopo-base','selecionadas',
            '--degraus',self.args.degraus_base,'-d',str(self.args.duracao_base),'--aquecimento',str(self.args.aquecimento_base)])

    def manual(self):
        for n in [1,2,4,8]:
            self.manual_uma(n)

    def manual_uma(self,n):
        self.replicas(n)
        self.medir('manual-'+str(n),['-c',str(self.args.concorrencia),'-d',str(self.args.duracao)])

    def automatico(self):
        self.replicas(2)
        if not self.hpa:raise RuntimeError('HPA inicial ausente')
        h={'apiVersion':'autoscaling/v2','kind':'HorizontalPodAutoscaler','metadata':{'name':APP,'namespace':'aps'},'spec':self.hpa['spec']}
        salvar(self.pasta/'hpa-config.json',h)
        self.kube('apply','-f','-',entrada=json.dumps(h))
        try:
            self.medir('hpa',['--perfil','rampa','--rampa-inicio','1','--rampa-fim',str(self.args.concorrencia),
                       '--rampa-segundos',str(self.args.rampa_segundos),'--patamar',str(self.args.patamar),'--recuperacao',str(self.args.recuperacao)])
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
        if no not in self.workers:raise RuntimeError('Recusado drenar no de apoio')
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
        self.kube('set','image','deployment/'+APP,'api=aps-alagamento:'+VERSOES[1],'-n','aps')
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
        self.campanha['fim_utc']=agora()
        if self.campanha['falhas_restauracao']:self.campanha['status']='restauracao_incompleta'
        salvar(self.raiz/'campanha.json',self.campanha)

    def executar(self):
        def sinal(*_):
            self.parar.set()
            if self.filho and self.filho.poll() is None:self.filho.send_signal(signal.SIGINT)
        signal.signal(signal.SIGINT,sinal);signal.signal(signal.SIGTERM,sinal)
        if sys.platform=='darwin' and shutil.which('caffeinate'):
            # Assercao temporaria, encerrada automaticamente quando este PID termina.
            subprocess.Popen(['caffeinate','-i','-w',str(os.getpid())],stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.campanha['prevencao_suspensao']='caffeinate -i durante este processo; sem configuracao permanente'
        try:
            self.preflight();self.preparar()
            anterior=validar_substituicao(self.args.substitui,protocolo(self.args)) if self.args.substitui else None
            primeiro=anterior['repeticao'] if anterior else 1
            self.tentativa=anterior['tentativa']+1 if anterior else 1
            for numero in range(primeiro,primeiro+self.args.repeticoes):
                self.repeticao=numero
                self.pasta=self.raiz/('repeticao-%02d-tentativa-%02d'%(numero,self.tentativa))
                self.pasta.mkdir()
                registro={'repeticao':numero,'tentativa':self.tentativa,'pasta':self.pasta.name,
                    'protocolo':protocolo(self.args),'inicio_utc':agora(),'valida':False,
                    'substitui':self.args.substitui,'motivo_substituicao':self.args.motivo_substituicao,
                    'status':'executando'}
                self.campanha['repeticoes'].append(registro)
                try:
                    self.patch({'spec':{'template':self.original['spec']['template']}});self.pronto()
                    self.kube('delete','hpa',APP,'-n','aps','--ignore-not-found')
                    for nome in self.args.somente:
                        if self.parar.is_set():raise InterruptedError()
                        if nome.startswith('manual-'):self.manual_uma(int(nome.split('-')[1]))
                        elif nome=='rolling-update':self.rolling_uma()
                        else:{'base':self.base,'manual':self.manual,'hpa':self.automatico,'resiliencia':self.resiliencia,'rolling':self.rolling,'cache':self.cache}[nome]()
                    registro.update(valida=True,status='concluida')
                except Exception as e:
                    registro.update(status='interrompida' if isinstance(e,InterruptedError) else 'invalida',motivo=str(e))
                    raise
                finally:
                    registro['fim_utc']=agora();salvar(self.pasta/'repeticao.json',registro)
                    salvar(self.raiz/'campanha.json',self.campanha)
            self.campanha['status']='concluida'

        except Exception as e:
            self.campanha['erro']=str(e);self.campanha['status']='interrompida' if isinstance(e,InterruptedError) else 'invalida';raise
        finally:
            # Restauracao deve prosseguir mesmo apos Ctrl+C.
            self.parar.clear();self.pasta=self.raiz;self.restaurar()
        if self.campanha['falhas_restauracao']:
            self.campanha['status']='restauracao_incompleta'
            salvar(self.raiz/'campanha.json',self.campanha)
            raise RuntimeError('Restauracao incompleta; consultar campanha.json antes de continuar.')
        return self.pasta


def argumentos(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--somente',nargs='+',choices=['base','manual','hpa','resiliencia','rolling','cache','manual-1','manual-2','manual-4','manual-8','rolling-update'],default=['base','manual','hpa','resiliencia','rolling','cache'])
    p.add_argument('--duracao',type=int,default=60,help='Duracao de cada escala manual e modo de cache; aquecimento descartado de 5 s na analise.')
    p.add_argument('--concorrencia',type=int,default=8,help='Mesma carga na escala manual e cache; resiliencia/rolling usam 2.')
    p.add_argument('--duracao-evento',type=int,default=120,help='Segundos de cada troca/undo; acao em 20 s.')
    p.add_argument('--base-url',default=BASE_URL)
    p.add_argument('--saida')
    p.add_argument('--repeticoes',type=int,default=3)
    p.add_argument('--semente',type=int,default=2026)
    p.add_argument('--substitui',help='repeticao.json invalida anterior; exige mesmo protocolo e uma repeticao.')
    p.add_argument('--motivo-substituicao',default='')
    p.add_argument('--degraus-base',default='1,2,4,8,16,32,64')
    p.add_argument('--duracao-base',type=float,default=25)
    p.add_argument('--aquecimento-base',type=float,default=5)
    p.add_argument('--aquecimento-comparacao',type=float,default=5,help='Aquecimento da analise de escala manual/cache, preservado no bruto.')
    p.add_argument('--rampa-segundos',type=int,default=120)
    p.add_argument('--patamar',type=int,default=120)
    p.add_argument('--recuperacao',type=int,default=180)
    p.add_argument('--estabilidade',type=float,default=20)
    p.add_argument('--recuperacao-timeout',type=float,default=180)
    p.add_argument('--cpu-recuperacao-max-m',type=float,default=100)
    a=p.parse_args(argv)
    if not 0<=a.aquecimento_comparacao<a.duracao:p.error('Aquecimento de comparacao deve ser nao negativo e menor que duracao.')
    if not 20<=a.duracao<=600 or not 2<=a.concorrencia<=64:p.error('Use 20-600 s e 2-64 trabalhadores.')
    if not 75<=a.duracao_evento<=300:p.error('Use 75-300 s por troca/undo.')
    if a.base_url not in [BASE_URL,BASE_URL.replace('localhost','127.0.0.1')]:p.error('Somente o Ingress local do laboratorio corrigido na porta 30082.')
    if not 1<=a.repeticoes<=10:p.error('Use 1-10 repeticoes.')
    if len(a.somente)!=len(set(a.somente)) or ('manual' in a.somente and any(n.startswith('manual-') for n in a.somente)) or ('rolling' in a.somente and 'rolling-update' in a.somente):p.error('Nao repetir ou sobrepor cenarios na mesma repeticao.')
    if a.substitui and (a.repeticoes!=1 or not a.motivo_substituicao.strip()):p.error('Substituicao exige --repeticoes 1 e motivo explicito.')
    if a.motivo_substituicao and not a.substitui:p.error('Motivo exige --substitui.')
    carga.argumentos(['--perfil','base','--degraus',a.degraus_base,'-d',str(a.duracao_base),'--aquecimento',str(a.aquecimento_base),
        '--estabilidade',str(a.estabilidade),'--recuperacao-timeout',str(a.recuperacao_timeout),'--cpu-recuperacao-max-m',str(a.cpu_recuperacao_max_m)])
    carga.argumentos(['--perfil','rampa','--rampa-segundos',str(a.rampa_segundos),'--patamar',str(a.patamar),'--recuperacao',str(a.recuperacao)])
    if a.substitui:validar_substituicao(a.substitui,protocolo(a))
    return a

if __name__=='__main__':
    os.chdir(ROOT)
    print('Evidencias:',Laboratorio(argumentos()).executar())
