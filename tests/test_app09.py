"""APP-09: dados conhecidos e artefatos SIMULADOS; nenhuma carga ou cluster real."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts/desempenho'))
import carga
import graficos
import analise_campanha as analise
import analisar_etapa5 as historico


def salvar(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')

def criar(raiz,repeticoes=3,nomes=('manual-1','manual-2'),latencias=None,contagens=None):
    raiz.mkdir(parents=True)
    protocolo={'somente':list(nomes),'duracao':10,'concorrencia':2,'semente':2026,'aquecimento_comparacao':1}
    campanha={'versao':4,'tipo_evidencia':'simulado','status':'concluida','protocolo':protocolo,
              'config':{'repeticoes':repeticoes},'repeticoes':[],'resultados':[],'falhas_restauracao':[]}
    ambiente={'proveniencia':{'host_gerador':{'cpu_modelo':'CPU SIMULADA','cpus_logicas':2},'docker_engine_recursos':{'cpus':2},
                'git_commit':'simulado','sha256_scripts':{'coletor':'fixture'}},
              'nodes':[{'nome':'worker-simulado','capacidade':{'cpu':'2'},'node_info':{'kubeletVersion':'fixture'}}],
              'workloads':[{'nome':'api-alagamento','containers':[{'imagem':'aps-alagamento:experimentos-v0','resources':{'requests':{'cpu':'100m'}}}]}]}
    salvar(raiz/'ambiente.json',ambiente)
    for numero in range(1,repeticoes+1):
        pasta=raiz/f'repeticao-{numero:02d}-tentativa-01';pasta.mkdir()
        rep={'repeticao':numero,'tentativa':1,'pasta':pasta.name,'valida':True,'status':'concluida','protocolo':protocolo,
             'substitui':None,'motivo_substituicao':''}
        campanha['repeticoes'].append(rep);salvar(pasta/'repeticao.json',rep)
        for nome in nomes:
            p=pasta/nome;p.mkdir()
            m={'versao':4,'run_id':f'sim-r{numero}-{nome}','status':'concluido','observado_s':10,'fim_http_s':10,
                'inicio_carga_utc':'2026-12-02T12:00:00Z','fim_utc':'2026-12-02T12:00:10Z',
                'config':{'apis':['alagamento'],'metodo':'GET' if 'cache' in nome else 'POST','rota':None,
                          'semente':2026,'perfil':'curto','versoes_esperadas':['experimentos-v0']},
                'dataset':{'sha256_cadastro':'cadastro-simulado-estavel'},'coleta':{'lacunas':0},
                'etapas':[{'nome':'curto','duracao_s':10,'concorrencia_por_api':2}],
                'kubernetes_inicial':[{'api':'alagamento','imagem':'aps-alagamento:experimentos-v0','replicas_prontas':int(nome[-1]) if nome.startswith('manual-') else 1,
                    'replicas_desejadas':int(nome[-1]) if nome.startswith('manual-') else 1,'replicas_atuais':int(nome[-1]) if nome.startswith('manual-') else 1,'hpa_presente':False,
                    'cpu_limite':'500m','memoria_limite':'256Mi','cpu_request':'100m','memoria_request':'128Mi'}],
                'ambiente':{'cluster':{'imagens_pods':[{'imagens':[{'imagem':'aps-alagamento:experimentos-v0','id':'sha256:simulado'}]}]}}}
            salvar(p/'execucao.json',m)
            graficos.salvar_csv(p/'serie-segundos.csv',[{'desvio_relogio_s':0}])
            rows=[]
            lat=latencias[numero-1] if latencias else 10*numero
            qtd=contagens.get((numero,nome),4) if contagens else 4
            for i in range(qtd):
                inicio=2+i*(5/max(1,qtd));fim=inicio+lat/1000
                rows.append({'api':'alagamento','tipo_sensor':'CONSULTA','etapa':'curto','inicio_s':inicio,'fim_s':fim,'duracao_ms':lat,
                             'status':200 if 'cache' in nome else 201,'resultado':'sucesso','erro':'','pod':'pod-simulado','versao':'experimentos-v0','metodo':m['config']['metodo']})
            graficos.salvar_csv(p/'http.csv',rows,carga.HTTP_COLUNAS)
            graficos.salvar_csv(p/'kubernetes.csv',[],carga.K8S_COLUNAS)
            graficos.salvar_csv(p/'recursos.csv',[{'tempo_s':2,'hora_utc':'','pod':'banco-0','container':'postgres','cpu_m':10,'memoria_mib':20,'erro':''}],carga.RECURSOS_COLUNAS)
            (p/'eventos.jsonl').write_text(json.dumps({'evento':'inicio_carga','monotonico_s':100,'origem_monotonico_s':100})+'\n')
            (p/'observacoes.jsonl').write_text(json.dumps({'monotonico_s':100,'desejadas':int(nome[-1]) if nome.startswith('manual-') else 1,'prontas':int(nome[-1]) if nome.startswith('manual-') else 1,'pods':[]})+'\n')
            campanha['resultados'].append({'nome':nome,'pasta':str(p.relative_to(raiz)),'repeticao':numero,'tentativa':1,'valida':True})
    salvar(raiz/'campanha.json',campanha)
    return campanha


def hashes(pasta):return {str(p.relative_to(pasta)):hashlib.sha256(p.read_bytes()).hexdigest() for p in pasta.rglob('*') if p.is_file()}


class App09Test(unittest.TestCase):
    def test_percentil_agrupado_nao_e_mediana_dos_p95(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,2,('manual-1',),[1,1000],{(1,'manual-1'):99,(2,'manual-1'):1})
            r=analise.analisar([p],Path(t)/'analise',figuras=False)
            s=r['sinteses'][0]
            self.assertEqual(s['variacao']['p95_ms']['mediana'],500.5)
            self.assertEqual(s['percentis_comparacao_agrupados']['p95_ms'],1)
            self.assertEqual(s['variacao']['p95_ms']['n'],2)

    def test_ganho_usa_base_da_mesma_repeticao(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,3,contagens={(1,'manual-1'):2,(1,'manual-2'):8,(2,'manual-1'):10,(2,'manual-2'):20,(3,'manual-1'):4,(3,'manual-2'):4})
            r=analise.analisar([p],Path(t)/'analise',figuras=False)
            gs=[d for d in r['por_repeticao'] if d['cenario']=='manual-2']
            self.assertEqual([d['ganho_medido'] for d in gs],[4,2,1])
            self.assertEqual([d['referencia_repeticao'] for d in gs],[1,2,3])
            self.assertEqual(r['sinteses'][1]['variacao']['ganho_medido']['mediana'],2)
            self.assertIsNone(gs[0]['fracao_serial_estimada'])

    def test_regeneracao_em_destino_novo_preserva_todos_os_brutos(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,1);antes=hashes(p)
            analise.analisar([p],Path(t)/'a',figuras=False);analise.analisar([p],Path(t)/'b',figuras=False)
            self.assertEqual(hashes(p),antes)
            with self.assertRaisesRegex(ValueError,'ja existe'):analise.analisar([p],Path(t)/'a',figuras=False)
            with self.assertRaisesRegex(ValueError,'sobrescrever'):analise.analisar([p],p,figuras=False)

    def test_duracao_aquecimento_erros_tardios_e_cpu_ausente(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,1,('manual-1',));q=p/'repeticao-01-tentativa-01/manual-1'
            m=analise.ler(q/'execucao.json');m.update(observado_s=11,fim_http_s=11,fim_utc='2026-12-02T12:00:11Z');salvar(q/'execucao.json',m)
            with (q/'http.csv').open('a',newline='') as f:csv.DictWriter(f,fieldnames=carga.HTTP_COLUNAS).writerow({'api':'alagamento','etapa':'curto','inicio_s':9.9,'fim_s':11,'duracao_ms':1100,'status':'','resultado':'falha','erro':'timeout','versao':''})
            graficos.salvar_csv(q/'recursos.csv',[],carga.RECURSOS_COLUNAS)
            r=analise.analisar([p],Path(t)/'a',figuras=False);d=r['por_repeticao'][0]
            self.assertEqual(d['duracao_metrica_s'],9);self.assertEqual(d['aquecimento_s'],1)
            self.assertEqual(d['falhas'],0);self.assertEqual(d['falhas_brutas'],1);self.assertEqual(d['falhas_fora_janela'],1)
            self.assertIsNone(d['cpu_banco_media_m'])
            self.assertIn('1/5',(Path(t)/'a/README.md').read_text())

    def test_uma_falha_muito_rara_nunca_vira_zero_na_tabela(self):
        percentual=graficos.formatar_percentual(100/1000000)
        self.assertNotEqual(percentual,'0,00');self.assertIn('0,0001',percentual)
        self.assertEqual(graficos.formatar_percentual(0),'0,00')
        self.assertEqual(graficos.formatar_percentual(None),'—')

    def test_idle_sem_amostras_nao_e_zero_de_capacidade_e_tardias_contam(self):
        m={'etapas':[{'duracao_s':2,'concorrencia_por_api':2},{'duracao_s':8,'concorrencia_por_api':0}]}
        js=graficos.agregar([{'fim_s':3,'duracao_ms':1,'resultado':'falha'}],10,1)
        self.assertTrue(__import__('math').isnan(graficos.taxa_para_plot(js[4],m,'sucessos_por_s')))
        self.assertEqual(graficos.taxa_para_plot(js[3],m,'falhas_por_s'),1)
        self.assertIsNone(js[4]['p95_ms'])
        self.assertEqual(js[3]['falhas'],1)

    def test_protocolo_dataset_recurso_e_versao_divergentes_sao_rejeitados(self):
        for campo in ['dataset','recursos','versao']:
            with self.subTest(campo=campo),tempfile.TemporaryDirectory() as t:
                p=Path(t)/'origem';criar(p,2,('manual-1',));q=p/'repeticao-02-tentativa-01/manual-1'
                m=analise.ler(q/'execucao.json')
                if campo=='dataset':m['dataset']['sha256_cadastro']='outro'
                elif campo=='recursos':m['kubernetes_inicial'][0]['cpu_limite']='1000m'
                else:m['config']['versoes_esperadas']=['incompativel']
                salvar(q/'execucao.json',m)
                with self.assertRaises(ValueError):analise.analisar([p],Path(t)/'a',figuras=False)
                self.assertEqual(analise.ler(Path(t)/'a/estado-geracao.json')['status'],'falhou')
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'a';b=Path(t)/'b';criar(a,1);criar(b,1)
            c=analise.ler(b/'campanha.json');c['protocolo']['concorrencia']=99;salvar(b/'campanha.json',c)
            with self.assertRaisesRegex(ValueError,'Protocolos'):analise.selecionar([a,b])

    def test_substituicao_explica_exclusao_e_nao_aumenta_n(self):
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'original';b=Path(t)/'substituta';ca=criar(a,1);cb=criar(b,1)
            pa=a/'repeticao-01-tentativa-01';r=analise.ler(pa/'repeticao.json');r.update(valida=False,status='invalida',motivo='relogio');salvar(pa/'repeticao.json',r);ca['repeticoes'][0]=r;salvar(a/'campanha.json',ca)
            velho=b/'repeticao-01-tentativa-01';novo=b/'repeticao-01-tentativa-02';velho.rename(novo)
            r=analise.ler(novo/'repeticao.json');r.update(pasta=novo.name,tentativa=2,substitui=str(pa/'repeticao.json'),motivo_substituicao='suspensao observada');salvar(novo/'repeticao.json',r);cb['repeticoes'][0]=r
            for v in cb['resultados']:v.update(tentativa=2,pasta=v['pasta'].replace(velho.name,novo.name))
            salvar(b/'campanha.json',cb)
            r=analise.analisar([a,b],Path(t)/'a',figuras=False)
            self.assertEqual(r['repeticoes_validas'],1);self.assertEqual(len(r['repeticoes_excluidas']),1)
            self.assertTrue(all(d['tentativa']==2 for d in r['por_repeticao']))
            # Arquivo alheio nao entra na exportacao; substituicao continua analisavel fora da origem.
            (a/'.env').write_text('fixture privada nao exportar')
            out=Path(t)/'publicado';analise.publicar([a,b],out,figuras=False)
            self.assertFalse(list(out.rglob('.env')))
            self.assertEqual(analise.ler(out/'analise/resumo-campanha.json')['repeticoes_validas'],1)
            for f in analise.ler(out/'manifesto-publicacao.json')['arquivos']:self.assertEqual(analise.sha(Path(f['origem'])),analise.sha(out/f['copia']))
            a.rename(Path(t)/'original-retirada');b.rename(Path(t)/'substituta-retirada')
            self.assertEqual(analise.analisar([out],Path(t)/'reanalise',figuras=False)['repeticoes_validas'],1)
            copia=out/analise.ler(out/'manifesto-publicacao.json')['arquivos'][0]['copia'];copia.write_text('alterada')
            with self.assertRaisesRegex(ValueError,'Hash da publicacao'):analise.selecionar([out])

    def test_duas_validas_sem_substituicao_nao_escolhe_melhor(self):
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'a';b=Path(t)/'b';criar(a,1);criar(b,1,latencias=[1])
            with self.assertRaisesRegex(ValueError,'ambigua'):analise.selecionar([a,b])

    def test_hpa_sem_amostras_nao_inventa_replicas_nem_recuperacao(self):
        d={'metadata':{'inicio_carga_utc':'2026-12-02T12:00:00Z','observado_s':10,'etapas':[{'duracao_s':10,'concorrencia_por_api':2}]},'observacoes':[],'http':[],'origem':100}
        r=historico.hpa_tempos(d,50)
        self.assertIsNone(r['replicas_max_prontas']);self.assertIsNone(r['patamar_aceitavel_s']);self.assertIsNone(r['primeira_decisao_s'])

    def test_base_preserva_fronteiras_aquecimento_e_falhas_excluidas(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,1,('base',));q=p/'repeticao-01-tentativa-01/base'
            m=analise.ler(q/'execucao.json');m.update(observado_s=10.03,fim_http_s=10.03,fim_utc='2026-12-02T12:00:10.030Z')
            m['config']['perfil']='base';m['etapas']=[{'nome':nome,'duracao_s':5,'concorrencia_por_api':i+1,'aquecimento_s':1} for i,nome in enumerate(['a','b'])];salvar(q/'execucao.json',m)
            linhas=[]
            for etapa,inicio,fim,ok in [('a',.5,.51,True),('a',1,1.02,True),('a',4.99,5.02,False),('b',6,6.04,True),('b',9.99,10.03,False)]:
                linhas.append({'api':'alagamento','etapa':etapa,'inicio_s':inicio,'fim_s':fim,'duracao_ms':(fim-inicio)*1000,'resultado':'sucesso' if ok else 'falha','status':201 if ok else '', 'erro':'' if ok else 'timeout','versao':'experimentos-v0' if ok else ''})
            graficos.salvar_csv(q/'http.csv',linhas,carga.HTTP_COLUNAS)
            r=analise.analisar([p],Path(t)/'a',figuras=False)
            a,b=r['por_repeticao'];self.assertEqual((a['total'],b['total']),(1,1))
            self.assertAlmostEqual(a['p95_ms'],20);self.assertAlmostEqual(b['p95_ms'],40)
            self.assertEqual((a['total_bruto'],b['total_bruto']),(3,2));self.assertEqual((a['falhas_brutas'],b['falhas_brutas']),(1,1))
            self.assertEqual(a['aquecimento_s'],1)

    def test_hpa_separa_decisao_prontidao_e_cpu_request_com_minimo_diferente(self):
        obs=[]
        for t,ready in [(0,4),(5,4),(7,5)]:
            obs.append({'hora_utc':f'2026-12-02T12:00:0{t}Z','monotonico_s':100+t,'prontas':ready,'desejadas':4 if t==0 else 5,
                'eventos_hpa':[] if t==0 else [{'hora':'2026-12-02T12:00:05Z','mensagem':'New size: 5'}],
                'hpa':{'currentMetrics':[{'resource':{'name':'cpu','current':{'averageUtilization':75}}}]}})
        d={'metadata':{'inicio_carga_utc':'2026-12-02T12:00:00Z','observado_s':10,'kubernetes_inicial':[{'replicas_prontas':4}],
            'etapas':[{'duracao_s':5,'concorrencia_por_api':8},{'duracao_s':5,'concorrencia_por_api':0}]},'hpa_config':{'spec':{'minReplicas':4}},'observacoes':obs,'http':[],'origem':100}
        r=historico.hpa_tempos(d,50)
        self.assertEqual(r['primeira_decisao_s'],5);self.assertEqual(r['primeiros_novos_prontos_s'],7)
        self.assertEqual(r['atraso_decisao_ate_prontidao_s'],2)
        self.assertEqual(r['linha_tempo'][1]['prontas'],4);self.assertEqual(r['linha_tempo'][1]['desejadas'],5)
        self.assertEqual(r['linha_tempo'][1]['cpu_percentual_request'],75)
        self.assertIsNone(r['patamar_aceitavel_s'])

    def test_ambiente_e_image_id_incompativeis_sao_rejeitados(self):
        with tempfile.TemporaryDirectory() as t:
            a=Path(t)/'a';b=Path(t)/'b';criar(a,1);criar(b,1)
            e=analise.ler(b/'ambiente.json');e['proveniencia']['host_gerador']['cpus_logicas']=99;salvar(b/'ambiente.json',e)
            with self.assertRaisesRegex(ValueError,'Ambiente'):analise.selecionar([a,b])
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'p';criar(p,2,('manual-1',));q=p/'repeticao-02-tentativa-01/manual-1/execucao.json'
            m=analise.ler(q);m['ambiente']['cluster']['imagens_pods'][0]['imagens'][0]['id']='outra-imagem';salvar(q,m)
            with self.assertRaisesRegex(ValueError,'IDs diferentes'):analise.analisar([p],Path(t)/'a',figuras=False)

    def test_sem_base_ganho_ausente_nao_impede_renderizar(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'p';criar(p,1,('manual-4',))
            r=analise.analisar([p],Path(t)/'a')
            self.assertIsNone(r['por_repeticao'][0]['ganho_medido'])
            self.assertTrue((Path(t)/'a/escala-manual-ganho_medido.png').exists())

    def test_contagem_rara_de_falhas_e_percentual_nao_zeram(self):
        sucesso={'resultado':'sucesso','duracao_ms':1,'erro':'','status':201,'pod':'simulado'}
        erro={'resultado':'falha','duracao_ms':10,'erro':'timeout','status':'','pod':''}
        s=graficos.estatisticas([sucesso]*50000+[erro],10)
        self.assertEqual((s['total'],s['falhas']),(50001,1))
        self.assertEqual(round(s['erros_percentual'],2),0)
        self.assertNotEqual(graficos.formatar_percentual(s['erros_percentual']),'0,00')

    def test_condicao_menor_que_planejado_nao_aparece_concluida(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'p';criar(p,1,('manual-1',));q=p/'repeticao-01-tentativa-01/manual-1/execucao.json'
            m=analise.ler(q);m['etapas'][0]['duracao_s']=60;salvar(q,m)
            with self.assertRaisesRegex(ValueError,'Duracao observada'):analise.analisar([p],Path(t)/'a',figuras=False)

    def test_auditoria_sem_figuras_confere_relogios_dos_brutos(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'p';criar(p,1,('manual-1',))
            self.assertEqual(len(analise.auditar([p])['condicoes']),1)
            q=p/'repeticao-01-tentativa-01/manual-1/execucao.json'
            m=analise.ler(q);m['fim_utc']='2026-12-02T12:10:10Z';salvar(q,m)
            with self.assertRaisesRegex(ValueError,'Relogios invalidos'):analise.auditar([p])

    def test_estabilidade_sem_degradacao_nao_e_tempo_de_recuperacao(self):
        http=[]
        for t in [5,10]:
            for i in range(25):
                fim=t+.1+i*.1
                http.append({'inicio_s':fim-.01,'fim_s':fim,'duracao_ms':10,'resultado':'sucesso','erro':'','status':201,'versao':'v0','pod':'sim'})
        http.append({**http[-1],'inicio_s':15.09,'fim_s':15.1})
        d={'origem':100,'eventos':[{'evento':'inicio_acao','monotonico_s':105}], 'observacoes':[],'http':http}
        r=historico.evento_tempos(d,50)
        self.assertFalse(r['degradacao_apos_evento'])
        self.assertIsNone(r['ate_patamar_normal_s'])
        self.assertEqual(r['confirmacao_estabilidade_s'],10)
        self.assertEqual(r['estado_recuperacao'],'nao_aplicavel_sem_degradacao')

    def test_figuras_csv_pdf_e_rotulo_simulado(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'origem';criar(p,1);out=Path(t)/'analise'
            r=analise.analisar([p],out)
            self.assertEqual(r['tipo_evidencia'],'simulado')
            self.assertTrue((out/'relatorio-campanha.pdf').read_bytes().startswith(b'%PDF'))
            self.assertTrue((out/'r1-t1-manual-1-latencia.png').read_bytes().startswith(b'\x89PNG'))
            self.assertTrue((out/'escala-manual-ganho_medido.png').exists())
            self.assertIn('SIMULADO',(out/'README.md').read_text())
            self.assertTrue((out/'repeticoes.csv').exists());self.assertTrue((out/'sinteses.csv').exists())

if __name__=='__main__':unittest.main()
