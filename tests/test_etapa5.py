"""Validacoes deterministicas do planejamento e da analise; sem cluster real."""
import copy,json,sys,tempfile,unittest,csv,gzip
import time
from datetime import datetime,timezone
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/desempenho'))
import carga,experimentos,preparar_etapa5 as prep,analisar_etapa5 as analise,consolidar_etapa5 as consolidacao

class Etapa5Test(unittest.TestCase):
    def test_interrompe_ao_detectar_suspensao_em_vez_de_seguir_medindo(self):
        with patch.object(experimentos.time,'time',return_value=200),patch.object(experimentos.time,'perf_counter',return_value=20):
            with self.assertRaisesRegex(RuntimeError,'Relogios divergiram'):
                experimentos.verificar_continuidade(100,10)
        with patch.object(experimentos.time,'time',return_value=110.1),patch.object(experimentos.time,'perf_counter',return_value=20):
            experimentos.verificar_continuidade(100,10)

    def test_calibracao_nao_compara_monotonicos_de_processos_distintos(self):
        relogio=Mock();relogio.now.return_value=datetime(2026,11,13,12,0,2,tzinfo=timezone.utc)
        relogio.fromisoformat=datetime.fromisoformat
        with patch.object(experimentos,'datetime',relogio),patch.object(experimentos.time,'perf_counter',return_value=100):
            origem=experimentos.origem_orquestrador({'inicio_carga_utc':'2026-11-13T12:00:00Z','inicio_monotonico_s':.1})
        self.assertEqual(origem,98)

    def test_inicio_monotonico_publicado_enquanto_http_esta_ativo(self):
        from test_desempenho import ServidorSimulado,snapshots
        with tempfile.TemporaryDirectory() as temp, ServidorSimulado() as server, patch('builtins.print'):
            pasta=Path(temp)/'carga'
            args=carga.argumentos(['--api','alagamento','--base-url',server.url,'--saida',str(pasta),'-d','.6','-c','1'])
            with ThreadPoolExecutor(max_workers=1) as executor:
                f=executor.submit(carga.executar,args,consulta_k8s=snapshots,intervalo=.1,
                                  consulta_recursos=lambda *_:[],consulta_ambiente=lambda *_:{})
                fim=time.perf_counter()+3;observado=False
                while time.perf_counter()<fim and not f.done():
                    try:m=json.loads((pasta/'execucao.json').read_text())
                    except (OSError,ValueError):m={}
                    if m.get('inicio_monotonico_s') and m['status']=='executando':
                        observado=True;break
                    time.sleep(.01)
                self.assertTrue(observado)
                self.assertEqual(f.result()[0],0)

    def test_rampa_crescente_e_recuperacao_sem_envios(self):
        es=carga.etapas_perfil('rampa',rampa_inicio=1,rampa_fim=8,rampa_segundos=120,patamar=120,recuperacao=180)
        self.assertEqual([es[0]['concorrencia_por_api'],es[119]['concorrencia_por_api'],es[-1]['concorrencia_por_api']],[1,8,0])
        self.assertEqual(sum(e['duracao_s'] for e in es),420)
        self.assertEqual([e['concorrencia_por_api'] for e in es[:120]],sorted(e['concorrencia_por_api'] for e in es[:120]))
        for args in [['--perfil','rampa','-c','3'],['--rampa-inicio','9','--rampa-fim','8'],['--rampa-segundos','0']]:
            with self.assertRaises(SystemExit),patch('sys.stderr'):carga.argumentos(args)

    def test_relogios_rejeitam_pausa_no_idle_e_salto_durante_http(self):
        m={'inicio_carga_utc':'2026-11-13T12:00:00Z','fim_utc':'2026-11-13T12:00:20Z','observado_s':20}
        self.assertTrue(analise.conferir_relogios(m,[{'desvio_relogio_s':.01}])['valido'])
        self.assertFalse(analise.conferir_relogios(m,[{'desvio_relogio_s':7}])['valido'])
        m['fim_utc']='2026-11-13T12:10:20Z'
        self.assertFalse(analise.conferir_relogios(m,[{'desvio_relogio_s':0}])['valido'])

    def test_janela_pequena_nao_simula_degradacao_mas_erro_ainda_conta(self):
        linhas=[{'inicio_s':t+i*.01,'fim_s':t+.01+i*.01,'duracao_ms':10,'resultado':'sucesso',
                 'status':201,'erro':'','versao':'v0','pod':'p'} for t in [5,10] for i in range(25)]
        linhas.append({'inicio_s':20,'fim_s':21,'duracao_ms':1000,'resultado':'sucesso','status':201,'erro':'','versao':'v0','pod':'p'})
        d={'origem':0,'eventos':[{'evento':'inicio_acao','monotonico_s':1}],
           'observacoes':[{'monotonico_s':0,'pods':[]}],'http':linhas}
        self.assertFalse(analise.evento_tempos(d,50)['degradacao_apos_evento'])
        linhas[-1].update(resultado='falha',erro='timeout',status='')
        self.assertTrue(analise.evento_tempos(d,50)['degradacao_apos_evento'])
        self.assertEqual(analise.evento_tempos(d,50)['falhas_apos_evento'],1)

    def test_hpa_alinha_decisao_prontidao_e_nao_inventa_retorno_sem_degradacao(self):
        origem='2026-11-13T12:00:00Z'
        evento={'hora':'2026-11-13T12:00:15Z','mensagem':'New size: 3','reason':'SuccessfulRescale'}
        obs=[{'monotonico_s':100+t,'hora_utc':f'2026-11-13T12:00:{t:02d}Z','desejadas':3 if t>=15 else 2,
              'prontas':3 if t>=25 else 2,'eventos_hpa':[evento] if t>=15 else [],'hpa':{'currentMetrics':[
              {'resource':{'name':'cpu','current':{'averageUtilization':70}}}]}} for t in [0,15,25,30]]
        http=[{'fim_s':t+.1+i*.01,'duracao_ms':10,'resultado':'sucesso','erro':''} for t in [5,10,15,20,25,30] for i in range(25)]
        d={'origem':100,'metadata':{'inicio_carga_utc':origem,'observado_s':35,'etapas':[{'duracao_s':35,'concorrencia_por_api':2}]},'observacoes':obs,'http':http}
        # A consulta ao Deployment pode ter comecado antes da decisao do HPA.
        obs[1]['desejadas']=2
        obs[1]['hpa']['currentMetrics'][0]['resource']['current']['averageUtilization']=1
        r=analise.hpa_tempos(d,50)
        self.assertEqual(r['primeira_decisao_s'],15)
        self.assertEqual(r['primeiros_novos_prontos_s'],25)
        self.assertFalse(r['houve_degradacao']);self.assertIsNone(r['patamar_aceitavel_s'])
        for linha in http:
            if linha['fim_s']<10:linha['duracao_ms']=100
        r=analise.hpa_tempos(d,50)
        self.assertTrue(r['houve_degradacao']);self.assertGreaterEqual(r['patamar_aceitavel_s'],25)
        self.assertEqual(r['linha_tempo'][1]['cpu_percentual_request'],70)
        self.assertEqual(r['linha_tempo'][1]['desejadas'],3)

    def test_kubectl_multidocumento_sem_yaml_externo(self):
        self.assertEqual(list(prep.objetos_json('{"kind":"Service"}\n{"kind":"Deployment"}')),[{'kind':'Service'},{'kind':'Deployment'}])
        self.assertEqual(list(prep.objetos_json('{"items":[{"kind":"Service"}]}')),[{'kind':'Service'}])

    def test_copias_do_lab_separam_apis_e_apoio(self):
        d={'kind':'Deployment','metadata':{'name':'api-alagamento'},'spec':{'selector':{'matchLabels':{'app':'api-alagamento'}},'template':{'spec':{'containers':[{'image':'base','env':[{'name':'APP_VERSION','value':'antiga'},{'name':'DATABASE_URL','valueFrom':{'secretKeyRef':{'name':'aps-db','key':'DATABASE_URL'}}}]}]}}}}
        r=prep.adaptar(copy.deepcopy(d))
        self.assertEqual(d['spec']['template']['spec']['containers'][0]['image'],'base')
        self.assertEqual(r['spec']['template']['spec']['nodeSelector'],{'aps-papel':'api'})
        self.assertEqual(r['spec']['template']['spec']['containers'][0]['image'],'aps-alagamento:experimentos-v0')
        self.assertNotIn('APP_VERSION',[e['name'] for e in r['spec']['template']['spec']['containers'][0]['env']])
        d['metadata']['name']='banco';d['kind']='StatefulSet'
        self.assertEqual(prep.adaptar(d)['spec']['template']['spec']['nodeSelector'],{'aps-papel':'apoio'})

    def test_amdhahl_nao_inventa_fracao_para_regressao(self):
        self.assertAlmostEqual(analise.fracao_serial(1/(.1+.9/8),8),.1)
        self.assertEqual(analise.fracao_serial(8,8),0)
        self.assertIsNone(analise.fracao_serial(.5,8))
        self.assertIsNone(analise.fracao_serial(2,1))

    def test_patamar_exige_amostras_e_duas_janelas_sem_falha(self):
        linhas=[{'fim_s':t+.1+i*.01,'duracao_ms':10,'resultado':'sucesso'} for t in [5,10,15] for i in range(25)]
        self.assertEqual(analise.recuperar_patamar(linhas,0,50),15)
        self.assertIsNone(analise.recuperar_patamar([],0,50))
        linhas[0]['resultado']='falha'
        self.assertIsNone(analise.recuperar_patamar(linhas,0,50))

    def test_reutiliza_cadastros_sem_post_e_rejeita_sensor_de_outra_execucao(self):
        sensores=[{'id':i+1,'nome':tipo,'tipo':tipo} for i,(tipo,_,_) in enumerate(carga.APIS['alagamento']['medidas'])]
        cliente=Mock();cliente.enviar.side_effect=lambda m,p:(200,json.dumps({'status':'ready'} if 'health' in p else sensores))
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'execucao.json';p.write_text(json.dumps({'sensores':{'alagamento':sensores}}))
            r=carga.reutilizar_sensores(cliente,['alagamento'],p)
            self.assertEqual(len(r['alagamento']),3)
            self.assertTrue(all(c.args[0]=='GET' for c in cliente.enviar.call_args_list))
            sensores[0]['nome']='outra execucao'
            with self.assertRaises(ValueError):carga.reutilizar_sensores(cliente,['alagamento'],p)
            p.write_text('{}')
            with self.assertRaisesRegex(ValueError,'sem cadastro'):carga.reutilizar_sensores(cliente,['alagamento'],p)

    def test_restauracao_tenta_hpa_apesar_de_falha_na_patch(self):
        with tempfile.TemporaryDirectory() as temp:
            a=experimentos.argumentos(['--saida',str(Path(temp)/'campanha')]);lab=experimentos.Laboratorio(a)
            lab.original={'spec':{'template':{'spec':{}},'replicas':2}};lab.hpa={'spec':{'minReplicas':2,'maxReplicas':10}}
            lab.kube=Mock(return_value='');lab.patch=Mock(side_effect=RuntimeError('falha simulada'));lab.pronto=Mock();lab.pods=Mock(return_value=[]);lab.get=Mock(return_value={'items':[]})
            lab.restaurar()
            self.assertEqual(len(lab.campanha['falhas_restauracao']),1)
            self.assertTrue(any(c.args[:3]==('apply','-f','-') for c in lab.kube.call_args_list))

    def test_analise_publica_graficos_e_preserva_somente_evidencias(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'origem';root.mkdir();nomes=['manual-1','manual-2','sem-cache','com-cache']
            (root/'campanha.json').write_text(json.dumps({'resultados':[{'nome':n} for n in nomes]}))
            (root/'credenciais.env').write_text('nao deve ser publicado')
            for nome in nomes:
                p=root/nome;p.mkdir()
                m={'run_id':'simulado','status':'concluido','observado_s':20,'fim_http_s':20,
                   'inicio_monotonico_s':.1,'inicio_carga_utc':'2026-11-13T12:00:00Z','fim_utc':'2026-11-13T12:00:20Z',
                   'config':{'apis':['alagamento'],'perfil':'curto','metodo':'GET'},
                   'etapas':[{'nome':'curto','duracao_s':20,'concorrencia_por_api':2}]}
                (p/'execucao.json').write_text(json.dumps(m))
                (p/'serie-segundos.csv').write_text('desvio_relogio_s\n0\n')
                (p/'eventos.jsonl').write_text(json.dumps({'evento':'inicio_carga','monotonico_s':100,'origem_monotonico_s':100})+'\n')
                (p/'observacoes.jsonl').write_text('\n'.join(json.dumps({'monotonico_s':t,'desejadas':1,'prontas':1}) for t in [100,110,120]))
                with (p/'http.csv').open('w',newline='') as f:
                    wr=csv.DictWriter(f,fieldnames=carga.HTTP_COLUNAS);wr.writeheader()
                    for t in [6,10,16,19]:
                        wr.writerow({'api':'alagamento','tipo_sensor':'CONSULTA','etapa':'curto','inicio_s':t-.02,'fim_s':t,
                                     'duracao_ms':20,'status':200,'resultado':'sucesso','erro':'','metodo':'GET','pod':'api-alagamento-teste','versao':'v0'})
                with (p/'kubernetes.csv').open('w',newline='') as f:
                    wr=csv.DictWriter(f,fieldnames=carga.K8S_COLUNAS);wr.writeheader()
                with (p/'recursos.csv').open('w',newline='') as f:
                    wr=csv.DictWriter(f,fieldnames=carga.RECURSOS_COLUNAS);wr.writeheader()
                    wr.writerow({'tempo_s':10,'pod':'banco-0','cpu_m':12,'erro':''})
            r=analise.analisar(root)
            self.assertEqual(r['manual'][0]['ganho_medido'],1)
            self.assertEqual(r['com-cache']['stats']['cpu_banco_media_m'],12)
            self.assertTrue((root/'escala-manual.png').read_bytes().startswith(b'\x89PNG'))
            self.assertTrue((root/'hpa').exists() is False)
            destino=Path(temp)/'publicado';analise.publicar(root,destino)
            self.assertFalse((destino/'credenciais.env').exists())
            self.assertEqual((root/'manual-1/http.csv').read_bytes(),(destino/'manual-1/http.csv').read_bytes())
            self.assertTrue((destino/'com-cache/experimento.png').exists())
            with self.assertRaises(FileExistsError):analise.publicar(root,destino)
            # Falha iniciada durante a carga e concluida na drenagem nao pode desaparecer.
            p=root/'manual-1';m=json.loads((p/'execucao.json').read_text())
            m.update(observado_s=21,fim_http_s=21,fim_utc='2026-11-13T12:00:21Z')
            (p/'execucao.json').write_text(json.dumps(m))
            with (p/'http.csv').open('a',newline='') as f:
                csv.DictWriter(f,fieldnames=carga.HTTP_COLUNAS).writerow({'api':'alagamento','etapa':'curto',
                    'inicio_s':19.99,'fim_s':21,'duracao_ms':1010,'resultado':'falha','erro':'timeout',
                    'status':'','metodo':'GET','pod':'','versao':''})
            self.assertEqual(analise.carregar(p)['stats']['falhas'],1)
            self.assertEqual(analise.carregar(p)['stats']['total'],5)
            self.assertEqual(analise.carregar(p,5)['stats']['fora_janela_comparacao'],1)


    def test_consolidacao_escolhe_repeticao_valida_e_recusa_parametros_diferentes(self):
        with tempfile.TemporaryDirectory() as temp:
            original=Path(temp)/'original';novo=Path(temp)/'novo';original.mkdir();novo.mkdir()
            (original/'campanha.json').write_text(json.dumps({'resultados':[]}))
            (novo/'campanha.json').write_text(json.dumps({'fim_utc':'2026-11-14T12:00:00Z','falhas_restauracao':[],
                                                         'resultados':[{'nome':'manual-4'}]}))
            for nome in consolidacao.CENARIOS:
                p=original/nome;p.mkdir()
                m={'run_id':nome,'status':'concluido','observado_s':20,'inicio_carga_utc':'2026-11-13T12:00:00Z',
                   'fim_utc':'2026-11-13T12:00:20Z','config':{'metodo':'POST','base_url':'http://localhost:30081'},
                   'etapas':[{'duracao_s':20,'concorrencia_por_api':8}]}
                (p/'execucao.json').write_text(json.dumps(m));(p/'serie-segundos.csv').write_text('desvio_relogio_s\n0\n')
            p=novo/'manual-4';p.mkdir()
            m=json.loads((original/'manual-4/execucao.json').read_text());(p/'execucao.json').write_text(json.dumps(m))
            (p/'serie-segundos.csv').write_text('desvio_relogio_s\n0\n')
            (original/'manual-4/serie-segundos.csv').write_text('desvio_relogio_s\n9\n')
            _,_,rs=consolidacao.selecionar(original,novo)
            self.assertEqual(rs['manual-4']['pasta'],p)
            m['etapas'][0]['duracao_s']=30;(p/'execucao.json').write_text(json.dumps(m))
            with self.assertRaisesRegex(ValueError,'mesma carga'):consolidacao.selecionar(original,novo)

    def test_hash_http_comprime_sem_alterar_as_medicoes(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp);(p/'http.csv').write_bytes(b'api,status\nalagamento,201\n')
            esperado=consolidacao.sha_http(p)
            with gzip.open(p/'http.csv.gz','wb') as f:f.write((p/'http.csv').read_bytes())
            (p/'http.csv').unlink()
            self.assertEqual(consolidacao.sha_http(p),esperado)

    def test_recusa_alvo_fora_do_laboratorio(self):
        with self.assertRaises(SystemExit),patch('sys.stderr'):experimentos.argumentos(['--base-url','http://localhost:30080'])
        with tempfile.TemporaryDirectory() as temp:
            lab=experimentos.Laboratorio(experimentos.argumentos(['--saida',str(Path(temp)/'campanha')]))
            lab.get=Mock(return_value={'metadata':{'labels':{}}});lab.kube=Mock()
            with self.assertRaisesRegex(RuntimeError,'Namespace'):lab.preflight()
            lab.kube.assert_not_called()

if __name__=='__main__':unittest.main()
