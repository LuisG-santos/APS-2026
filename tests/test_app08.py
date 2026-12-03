"""APP-08: orquestracao simulada e HTTP local; nao constitui ensaio de capacidade."""
import copy
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/desempenho'))
import carga
import experimentos
import metadados
import preparar_etapa5 as prep
from test_desempenho import ServidorSimulado, snapshots


def recursos(*_):
    return [{'pod':a+'-teste','container':'api','cpu_m':1,'memoria_mib':10,'erro':''}
            for a in ['api-alagamento','banco','aps-gateway']]


class App08Test(unittest.TestCase):
    def test_snapshot_registra_probes_sem_exportar_ambiente_sensivel(self):
        lab=object.__new__(experimentos.Laboratorio)
        objeto={'metadata':{'name':'fila'},'spec':{'replicas':1,'template':{'spec':{'containers':[{
            'name':'rabbitmq','image':'rabbitmq:versao-sintetica','resources':{},
            'livenessProbe':{'exec':{'command':['verificar-processo']}},
            'readinessProbe':{'tcpSocket':{'port':5672}},
            'env':[{'name':'CREDENCIAL','value':'segredo-sintetico-nao-exportar'}]
        }]}}}}
        lab.get=Mock(return_value={'items':[objeto]})
        snapshot=lab.snapshot_workloads()
        self.assertEqual(snapshot[0]['containers'][0]['probes']['readinessProbe'],{'tcpSocket':{'port':5672}})
        self.assertNotIn('segredo-sintetico',json.dumps(snapshot))
        # Probes afetam o ambiente experimental e precisam impedir combinacoes.
        from analise_campanha import assinatura_ambiente
        primeiro=assinatura_ambiente({'workloads':snapshot})
        objeto['spec']['template']['spec']['containers'][0]['readinessProbe']={'exec':{'command':['outra-verificacao']}}
        segundo=assinatura_ambiente({'workloads':lab.snapshot_workloads()})
        self.assertNotEqual(primeiro,segundo)

    def test_kubectl_informa_categoria_sem_exportar_stderr_ou_credencial(self):
        for stderr,categoria in [('context deadline exceeded: segredo-sintetico','prazo excedido'),
                                 ('Forbidden token=segredo-sintetico','permissões')]:
            resposta=subprocess.CompletedProcess([],1,'',stderr)
            with patch.object(carga.subprocess,'run',return_value=resposta):
                with self.assertRaises(RuntimeError) as erro:carga.consultar_kubernetes('teste','aps',[])
            self.assertIn(categoria,str(erro.exception));self.assertIn('código 1',str(erro.exception))
            self.assertNotIn('segredo-sintetico',str(erro.exception))

    def carga_local(self,server,pasta,opcoes=(),coleta=snapshots):
        args=carga.argumentos(['--api','alagamento','--base-url',server.url,'--saida',str(pasta),'-d','.3',*(['-c','1'] if 'base' not in opcoes else []),*opcoes])
        with patch.object(carga,'ambiente_host',return_value={'simulado':True}),patch('builtins.print'):
            rc,_=carga.executar(args,consulta_k8s=coleta,consulta_recursos=recursos,consulta_ambiente=lambda *_:{},intervalo=.05)
        return rc,json.loads((pasta/'execucao.json').read_text())

    def test_metadados_registram_commit_hardware_lacunas_e_nao_somam_nos(self):
        with patch.object(metadados,'consultar',return_value=None):m=metadados.ambiente_host()
        self.assertIsNone(m['docker_engine_recursos'])
        self.assertIn('docker_engine',m['lacunas'])
        self.assertIn('Não somar',m['nota_capacidade'])
        self.assertTrue(m['sha256_scripts'])
        self.assertNotIn('hostname',m['host_gerador'])
        self.assertIn('cpus_logicas',m['host_gerador'])

    def test_kubeconfig_explicito_sem_contexto_global(self):
        falso=subprocess.CompletedProcess([],0,json.dumps({'items':[]}), '')
        with patch.object(carga.subprocess,'run',return_value=falso) as r:
            carga.consultar_kubernetes('contexto-teste','aps',[],kubeconfig='sintetico-config')
        cmd=r.call_args.args[0]
        self.assertEqual(cmd[:5],['kubectl','--kubeconfig','sintetico-config','--context','contexto-teste'])
        self.assertNotIn('use-context',cmd)
        self.assertNotEqual(prep.CONTEXTO,'kind-aps-etapa5')
        self.assertNotEqual(prep.BASE_URL,'http://localhost:30081')

    def test_preparacao_isola_oito_secrets_e_nao_reusa_administrador(self):
        secretos={r['metadata']['name']:r['stringData'] for r in prep.secrets_novos()}
        self.assertEqual(len(secretos),8)
        self.assertEqual(set(secretos['aps-db']),{'POSTGRES_USER','POSTGRES_PASSWORD'})
        for schema,_ in prep.DOMINIOS:
            nome='aps-db-'+schema.replace('_','-')
            url=secretos[nome]['DATABASE_URL']
            self.assertIn('aps_'+schema+':',url);self.assertIn('schema='+schema,url)
            self.assertNotIn('postgres:',url)
        self.assertIn('ADMIN_DATABASE_URL',secretos['aps-lab-provisionamento'])
        job=prep.job_provisionar()['spec']['template']['spec']
        self.assertEqual(job['containers'][0]['envFrom'][0]['secretRef']['name'],'aps-lab-provisionamento')
        self.assertEqual(job['nodeSelector']['aps-papel'],'apoio')

    def test_preparador_recusa_namespace_alheio_antes_de_aplicar(self):
        with tempfile.TemporaryDirectory() as temp:
            config=Path(temp)/'config';config.write_text('fixture sintetica')
            with patch.object(prep,'KUBECONFIG',config),patch.object(prep,'run',return_value=prep.NOME),patch.object(prep,'kube',return_value=json.dumps({'metadata':{'labels':{}}})),patch.object(prep,'aplicar') as aplicar:
                with self.assertRaisesRegex(RuntimeError,'nao pertence'):prep.main([])
                aplicar.assert_not_called()

    def test_preparador_nao_regenera_secrets_parciais(self):
        with tempfile.TemporaryDirectory() as temp:
            config=Path(temp)/'config';config.write_text('fixture sintetica')
            def kube(*args,**kwargs):
                if args[:2]==('get','namespace'):return json.dumps({'metadata':{'labels':prep.LABEL}})
                return 'secret/aps-db' if args[:3]==('get','secret','aps-db') else ''
            with patch.object(prep,'KUBECONFIG',config),patch.object(prep,'run',return_value=prep.NOME),patch.object(prep,'kube',side_effect=kube),patch.object(prep,'aplicar') as aplicar:
                with self.assertRaisesRegex(RuntimeError,'parcial'):prep.main([])
                self.assertTrue(all(c.args[0]['kind']=='Namespace' for c in aplicar.call_args_list))

    def test_observador_preserva_lacuna_sem_fabricar_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            lab=self.laboratorio_falso(Path(temp)/'campanha')
            fim=threading.Event()
            def falhar(*_):fim.set();raise KeyError('snapshot incompleto')
            lab.get=falhar;lab.observar(lab.pasta,fim)
            linha=json.loads((lab.pasta/'observacoes.jsonl').read_text())
            self.assertEqual(lab.lacunas_observacao,1)
            self.assertIn('erro',linha);self.assertNotIn('prontas',linha)

    def test_wrapper_de_versao_nao_e_sobrescrito_por_env_do_pod(self):
        d={'kind':'Deployment','metadata':{'name':'api-alagamento'},'spec':{'selector':{'matchLabels':{'app':'api-alagamento'}},'template':{'spec':{'containers':[{'image':'aps-alagamento:app06-v1','env':[{'name':'APP_VERSION','value':'app06-v1'}]}]}}}}
        novo=prep.adaptar(d)
        self.assertEqual(d['spec']['template']['spec']['containers'][0]['env'][0]['value'],'app06-v1')
        self.assertEqual(novo['spec']['template']['spec']['containers'][0]['env'],[])
        self.assertEqual(novo['spec']['template']['spec']['containers'][0]['image'],'aps-alagamento:'+prep.VERSOES[0])

    def test_versao_antiga_bloqueia_preparacao_sem_post_de_leitura(self):
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado() as server:
            rc,m=self.carga_local(server,Path(temp)/'velha',['--versao-esperada','versao-nova'])
            self.assertEqual(rc,1);self.assertEqual(m['status'],'falha_preparacao')
            self.assertTrue(all(p.endswith('/send/sensor') for p,_ in server.recebidas))
            self.assertIn('dataset',m);self.assertIn('proveniencia',m)

    def test_versao_diverge_durante_carga_invalida_e_preserva_bruto(self):
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado() as server:
            contador=[0]
            def coleta(c,n,a):
                contador[0]+=1
                if contador[0]>=2:server.versao='incompativel'
                return snapshots(c,n,a)
            p=Path(temp)/'divergente'
            rc,m=self.carga_local(server,p,['--versao-esperada','teste'],coleta)
            self.assertEqual(rc,1);self.assertEqual(m['status'],'medicao_invalidada')
            self.assertTrue(m['invalidacoes']['versoes'])
            with (p/'http.csv').open() as f:linhas=list(csv.DictReader(f))
            self.assertTrue(any(l['erro']=='versao_divergente' for l in linhas))

    def test_erro_gateway_sem_cabecalho_e_resultado_http_nao_divergencia(self):
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado('gateway') as server:
            rc,m=self.carga_local(server,Path(temp)/'gateway',['--versao-esperada','teste'])
            self.assertEqual(rc,1);self.assertEqual(m['status'],'com_falhas')
            self.assertGreater(m['coleta']['falha'],0)
            self.assertNotIn('invalidacoes',m)

    def test_timeout_coleta_vira_lacuna_e_nao_sucesso(self):
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado() as server:
            contador=[0]
            def coleta(c,n,a):
                contador[0]+=1
                if contador[0]>1:raise subprocess.TimeoutExpired('kubectl simulado',1)
                return snapshots(c,n,a)
            rc,m=self.carga_local(server,Path(temp)/'lacuna',coleta=coleta)
            self.assertEqual(rc,1);self.assertGreater(m['coleta']['lacunas'],0)
            self.assertEqual(m['status'],'com_falhas')

    def test_suspensao_invalida_carga_sem_descartar_os_arquivos(self):
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado() as server:
            with patch.object(carga,'conferir_continuidade',side_effect=RuntimeError('suspensao simulada')):
                rc,m=self.carga_local(server,Path(temp)/'suspensa')
            self.assertEqual(rc,1);self.assertEqual(m['status'],'medicao_invalidada')
            self.assertTrue(m['invalidacoes']['relogio'])
            self.assertTrue((Path(temp)/'suspensa/http.csv').exists())

    def test_base_selecionada_aceita_hpa_em_outro_dominio(self):
        def coleta(c,n,apis):
            return [{'api':a,'replicas_desejadas':1,'replicas_atuais':1,'replicas_prontas':1,
                     'hpa_presente':False,'cpu_percentual':'','erro':''} for a in apis]
        with tempfile.TemporaryDirectory() as temp,ServidorSimulado() as server:
            rc,m=self.carga_local(server,Path(temp)/'base',['--perfil','base','--escopo-base','selecionadas',
                '--repeticoes','1','--degraus','1','--aquecimento','0'],coleta)
            self.assertEqual(rc,0)
            self.assertEqual([r['api'] for r in m['base_cluster_inicial']],['alagamento'])
            self.assertFalse(m['base_cluster_inicial'][0]['hpa_presente'])

    def test_recuperacao_insuficiente_impede_proximo_ensaio(self):
        args=carga.argumentos(['--api','alagamento','--estabilidade','.01','--recuperacao-timeout','.04'])
        linhas=[]
        with ServidorSimulado() as server:
            args.base_url=server.url
            with self.assertRaisesRegex(RuntimeError,'não estabilizou'):
                carga.aguardar_recuperacao(args,threading.Event(),snapshots,lambda *_:[],1,linhas.append)
        self.assertTrue(linhas);self.assertTrue(all(l['saudavel']==0 for l in linhas))

    def laboratorio_falso(self,saida,opcoes=()):
        lab=experimentos.Laboratorio(experimentos.argumentos(['--saida',str(saida),'--somente','manual',*opcoes]))
        def preflight():
            lab.original={'spec':{'template':{'spec':{}},'replicas':2}}
        lab.preflight=preflight;lab.preparar=Mock();lab.patch=Mock();lab.pronto=Mock();lab.kube=Mock()
        lab.manual=Mock();lab.restaurar=Mock()
        return lab

    def test_tres_repeticoes_tem_ids_distintos_e_restauracao(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(experimentos.signal,'signal'),patch.object(experimentos.shutil,'which',return_value=None):
            lab=self.laboratorio_falso(Path(temp)/'campanha')
            lab.executar()
            self.assertEqual(lab.manual.call_count,3);lab.restaurar.assert_called_once()
            registros=[json.loads(p.read_text()) for p in lab.raiz.glob('repeticao-*/repeticao.json')]
            self.assertEqual({r['repeticao'] for r in registros},{1,2,3})
            self.assertTrue(all(r['valida'] and r['tentativa']==1 for r in registros))

    def test_interrupcao_invalida_repeticao_e_tenta_restaurar(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(experimentos.signal,'signal'),patch.object(experimentos.shutil,'which',return_value=None):
            lab=self.laboratorio_falso(Path(temp)/'campanha');lab.manual.side_effect=InterruptedError()
            with self.assertRaises(InterruptedError):lab.executar()
            r=json.loads(next(lab.raiz.glob('repeticao-*/repeticao.json')).read_text())
            self.assertFalse(r['valida']);self.assertEqual(r['status'],'interrompida')
            lab.restaurar.assert_called_once();self.assertEqual(lab.manual.call_count,1)

    def test_falha_restauracao_nao_retorna_campanha_concluida(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(experimentos.signal,'signal'),patch.object(experimentos.shutil,'which',return_value=None):
            lab=self.laboratorio_falso(Path(temp)/'campanha',['--repeticoes','1'])
            lab.restaurar.side_effect=lambda:lab.campanha['falhas_restauracao'].append('falha sintetica')
            with self.assertRaisesRegex(RuntimeError,'Restauracao incompleta'):lab.executar()
            self.assertEqual(json.loads((lab.raiz/'campanha.json').read_text())['status'],'restauracao_incompleta')

    def test_substituicao_nao_e_repeticao_nova_e_preserva_invalida(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(experimentos.signal,'signal'),patch.object(experimentos.shutil,'which',return_value=None):
            args=experimentos.argumentos(['--somente','manual'])
            original={'repeticao':2,'tentativa':1,'valida':False,'protocolo':metadados.protocolo(args)}
            p=Path(temp)/'invalida.json';p.write_text(json.dumps(original));antes=p.read_bytes()
            lab=self.laboratorio_falso(Path(temp)/'substituta',['--repeticoes','1','--substitui',str(p),'--motivo-substituicao','suspensao observada'])
            lab.executar()
            r=json.loads(next(lab.raiz.glob('repeticao-*/repeticao.json')).read_text())
            self.assertEqual((r['repeticao'],r['tentativa']),(2,2));self.assertEqual(p.read_bytes(),antes)
            self.assertEqual(r['substitui'],str(p));self.assertEqual(lab.manual.call_count,1)
            original['valida']=True;p.write_text(json.dumps(original))
            with self.assertRaisesRegex(ValueError,'explicitamente inválida'):metadados.validar_substituicao(p,metadados.protocolo(args))
            original['valida']=False;p.write_text(json.dumps(original))
            with self.assertRaisesRegex(ValueError,'mesmo protocolo'):metadados.validar_substituicao(p,{})

if __name__=='__main__':unittest.main()
