"""Analise da campanha APP-08: repeticoes/tentativas e somente derivados de leitura."""
import csv
import hashlib
import json
import math
from pathlib import Path
from collections import defaultdict

import numpy as np
import graficos
from analisar_etapa5 import conferir_relogios, evento_tempos, hpa_tempos, fracao_serial

CENARIOS = ['base','manual-1','manual-2','manual-4','manual-8','hpa','pod-apagado','node-drenado',
            'rolling-update','rollout-undo','rolling-sem-prestop','sem-cache','com-cache']
GRUPOS = {'base':['base'], 'manual':['manual-1','manual-2','manual-4','manual-8'], 'hpa':['hpa'],
          'resiliencia':['pod-apagado','node-drenado'], 'rolling':['rolling-update','rollout-undo','rolling-sem-prestop'],
          'cache':['sem-cache','com-cache'], 'rolling-update':['rolling-update']}
BRUTOS = ['execucao.json','http.csv','http.csv.gz','kubernetes.csv','recursos.csv','serie-segundos.csv','eventos.jsonl','observacoes.jsonl']


def caminho(raiz, relativo):
    raiz=Path(raiz).resolve();p=Path(relativo)
    if p.is_absolute() or '..' in p.parts:raise ValueError('Caminho de evidencia fora da campanha')
    for parte in p.parts:
        raiz=raiz/parte
        if raiz.is_symlink():raise ValueError('Evidencia nao pode ser link simbolico')
    return raiz


def ler(p):
    if p.is_symlink():raise ValueError('Evidencia nao pode ser link simbolico')
    return json.loads(p.read_text(encoding='utf-8'))


def jsonl(p):return [json.loads(l) for l in p.read_text(encoding='utf-8').splitlines() if l.strip()] if p.exists() else []
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def canonico(v):return json.dumps(v,sort_keys=True,ensure_ascii=False,separators=(',',':'))


def variacao(valores):
    vs=[float(v) for v in valores if v is not None and math.isfinite(float(v))]
    return {'n':len(vs),'mediana':float(np.median(vs)) if vs else None,
            'minimo':min(vs) if vs else None,'maximo':max(vs) if vs else None}


def assinatura_ambiente(a):
    p=a.get('proveniencia',{})
    return {'host':p.get('host_gerador'),'docker':p.get('docker_engine_recursos'),
            'git_commit':p.get('git_commit'),'sha256_scripts':p.get('sha256_scripts'),
            'nodes':[{'nome':n['nome'],'capacidade':n.get('capacidade'),
                      'versoes':{k:v for k,v in n.get('node_info',{}).items() if k.endswith('Version') or k in ['architecture','osImage','operatingSystem']}}
                     for n in sorted(a.get('nodes',[]),key=lambda n:n['nome'])],
            'workloads':sorted(a.get('workloads',[]),key=lambda w:w['nome'])}


def selecionar(raizes):
    """Nao escolhe a melhor repeticao. Uma substituicao so sucede tentativas invalidas declaradas."""
    aliases={};entradas=[]
    for raiz in raizes:
        raiz=Path(raiz).resolve()
        if (raiz/'manifesto-publicacao.json').exists():
            manifest=ler(raiz/'manifesto-publicacao.json')
            permitidos=set(BRUTOS+['campanha.json','ambiente.json','estado-final.json','repeticao.json','dataset-cache.json','hpa-config.json','recuperacao.csv'])
            for arquivo in manifest['arquivos']:
                if Path(arquivo['copia']).name not in permitidos:raise ValueError('Arquivo nao permitido na publicacao')
                if sha(caminho(raiz,arquivo['copia']))!=arquivo['sha256']:raise ValueError('Hash da publicacao divergiu')
            for f in manifest['campanhas']:
                p=caminho(raiz,f['pasta']);entradas.append(p)
                aliases[p]=Path(f['origem']).resolve()
        else:entradas.append(raiz)
    raizes=entradas
    if len(set(raizes))!=len(raizes):raise ValueError('Campanha repetida na entrada')
    tentativas=[];fontes=[];protocolo=None;ambiente=None
    for raiz in raizes:
        c=ler(caminho(raiz,'campanha.json'))
        if c.get('versao',0)<4 or 'repeticoes' not in c:raise ValueError('Campanha historica: analisar separadamente da revisao APP-08')
        if protocolo is None:protocolo=c['protocolo']
        elif protocolo!=c['protocolo']:raise ValueError('Protocolos diferentes: nao combinar campanhas')
        a=ler(caminho(raiz,'ambiente.json'));ass=assinatura_ambiente(a);ass['contexto']=c.get('contexto')
        if ambiente is None:ambiente=ass
        elif ambiente!=ass:raise ValueError('Ambiente/commit/recursos diferentes: nao combinar campanhas')
        fontes.append({'pasta':str(raiz),'sha256_campanha':sha(raiz/'campanha.json'),'sha256_ambiente':sha(raiz/'ambiente.json'),
                       'status':c.get('status'),'falhas_restauracao':c.get('falhas_restauracao',[]),
                       'tipo_evidencia':c.get('tipo_evidencia','coleta')})
        for rep in c['repeticoes']:
            p=caminho(raiz,rep['pasta']);r=ler(caminho(p,'repeticao.json'))
            for k in ['repeticao','tentativa','valida','protocolo','substitui','motivo_substituicao']:
                if rep.get(k)!=r.get(k):raise ValueError('Registro de repeticao diverge da campanha: '+str(p))
            if any(type(r.get(k)) is not int or r[k]<1 for k in ['repeticao','tentativa']):raise ValueError('Identificacao de repeticao/tentativa invalida')
            if r['protocolo']!=protocolo:raise ValueError('Protocolo divergente na repeticao')
            resultados=[v for v in c['resultados'] if v.get('repeticao')==r['repeticao'] and v.get('tentativa')==r['tentativa']]
            tentativas.append({'raiz':raiz,'pasta':p,'registro':r,'resultados':resultados,
                               'restauracao_ok':not c.get('falhas_restauracao')})
    indice={str((t['pasta']/'repeticao.json').resolve()):t for t in tentativas}
    if len(indice)!=len(tentativas):raise ValueError('Tentativa duplicada')
    for t in tentativas:
        if t['raiz'] in aliases:indice[str(aliases[t['raiz']]/t['pasta'].relative_to(t['raiz'])/'repeticao.json')]=t
    for t in tentativas:
        r=t['registro']
        if r.get('substitui'):
            anterior=indice.get(str(Path(r['substitui']).resolve()))
            if not anterior:raise ValueError('Incluir tambem a campanha original da substituicao')
            a=anterior['registro']
            if a['valida'] is not False or not r.get('motivo_substituicao','').strip() or r['repeticao']!=a['repeticao'] or r['tentativa']!=a['tentativa']+1:
                raise ValueError('Substituicao invalida ou tentativa anterior valida')
        elif r['tentativa']!=1:raise ValueError('Tentativa adicional sem origem de substituicao')
    if len({f['tipo_evidencia'] for f in fontes})>1:raise ValueError('Nao combinar simulacao com coleta real')
    selecionadas=[];excluidas=[]
    for numero in sorted({t['registro']['repeticao'] for t in tentativas}):
        grupo=[t for t in tentativas if t['registro']['repeticao']==numero]
        validas=[t for t in grupo if t['registro']['valida'] is True and t['registro'].get('status')=='concluida' and t['restauracao_ok']]
        if len(validas)>1:raise ValueError('Duas tentativas validas para a mesma repeticao; selecao ambigua')
        selecionadas+=validas
        for t in grupo:
            if t not in validas:excluidas.append({'pasta':str(t['pasta']),'repeticao':numero,'tentativa':t['registro']['tentativa'],
                'motivo':t['registro'].get('motivo') or ('restauracao incompleta' if not t['restauracao_ok'] else 'tentativa nao concluida')})
    return selecionadas,excluidas,fontes,protocolo,ambiente


def carregar_condicao(t,nome,registro):
    if nome not in CENARIOS:raise ValueError('Cenario desconhecido')
    pasta=caminho(t['raiz'],registro['pasta'])
    if pasta.parent!=t['pasta']:raise ValueError('Condicao fora da repeticao')
    for n in BRUTOS:
        if (pasta/n).is_symlink():raise ValueError('Bruto nao pode ser link simbolico')
    m,h,k=graficos.ler_resultados(pasta);recursos=graficos.ler_recursos(pasta)
    fixo=int(nome.split('-')[1]) if nome.startswith('manual-') else 1 if nome in ['base','sem-cache','com-cache'] else None
    if fixo is not None:
        inicial=m.get('kubernetes_inicial',[])
        if len(inicial)!=1 or any(inicial[0].get(k)!=fixo for k in ['replicas_desejadas','replicas_atuais','replicas_prontas']) or inicial[0].get('hpa_presente') is not False:raise ValueError('Replicas/HPA nao correspondem a condicao declarada: '+nome)
    if not registro.get('valida') or m['status'] not in ['concluido','com_falhas'] or m.get('coleta',{}).get('lacunas'):
        raise ValueError('Condicao incompleta/invalidada: '+nome)
    if not h:raise ValueError('Condicao sem tentativas HTTP: '+nome)
    if m['observado_s']+1e-3<sum(e['duracao_s'] for e in m['etapas']):raise ValueError('Duracao observada menor que o protocolo: '+nome)
    if m['config'].get('apis')!=['alagamento']:raise ValueError('Campanha de referencia exige somente alagamento; usar graficos.py para carga das tres APIs')
    with (pasta/'serie-segundos.csv').open() as f:relogios=conferir_relogios(m,list(csv.DictReader(f)))
    if not relogios['valido']:raise ValueError('Relogios invalidos: '+nome)
    obs=jsonl(pasta/'observacoes.jsonl')
    if any(o.get('erro') for o in obs) or any(r.get('erro') for r in k+recursos):raise ValueError('Lacuna de coleta: '+nome)
    for r in recursos:
        if r.get('cpu_m') not in ['',None] and (not math.isfinite(float(r['cpu_m'])) or float(r['cpu_m'])<0):raise ValueError('CPU invalida')
    esperado=m['config'].get('versoes_esperadas',[])
    for r in h:
        vs=[float(r[v]) for v in ['inicio_s','fim_s','duracao_ms']]
        if any(not math.isfinite(v) or v<0 for v in vs) or vs[1]<vs[0]:raise ValueError('Medicao HTTP invalida')
        if esperado and ((r.get('versao') and r['versao'] not in esperado) or r['resultado']=='sucesso' and not r.get('versao')):raise ValueError('Versao HTTP divergente')
    ev=jsonl(pasta/'eventos.jsonl');origem=next((e['origem_monotonico_s'] for e in ev if e['evento']=='inicio_carga'),None)
    if origem is None:raise ValueError('Sincronizacao ausente: '+nome)
    if nome in ['pod-apagado','node-drenado','rolling-update','rollout-undo','rolling-sem-prestop'] and not {'inicio_acao','fim_acao'}<=set(e['evento'] for e in ev):raise ValueError('Acao nao comprovada nos eventos: '+nome)
    d={'metadata':m,'http':h,'kubernetes':k,'recursos':recursos,'eventos':ev,'observacoes':obs,'origem':origem,'relogios':relogios}
    if (t['pasta']/'hpa-config.json').exists():d['hpa_config']=ler(t['pasta']/'hpa-config.json')
    return pasta,d


def mesma_condicao(m,protocolo):
    c=m['config']
    return {'metodo':c.get('metodo'),'rota':c.get('rota'),'seed':c.get('semente'),
            'etapas':[{k:e.get(k) for k in ['duracao_s','concorrencia_por_api','aquecimento_s']} for e in m['etapas']],
            'dataset':m.get('dataset',{}).get('sha256_cadastro'),
            'aquecimento':protocolo.get('aquecimento_comparacao'),
            'recursos':[{k:r.get(k) for k in ['api','imagem','cpu_limite','memoria_limite','cpu_request','memoria_request']} for r in m.get('kubernetes_inicial',[])]}


def medidas(d,nome,protocolo):
    m,h=d['metadata'],d['http'];fim=graficos.fim_envios(m)
    if nome=='base':
        grupos=graficos.resumos_degraus(m,h,d['recursos'])
        for g in grupos:
            if not g['completo']:raise ValueError('Degrau da base incompleto')
            linhas=[r for r in h if r['etapa']==g['etapa'] and float(r['inicio_s'])>=g['inicio_s']+g['aquecimento_s'] and float(r['fim_s'])<=g['fim_s']]
            yield g['trabalhadores'],g['duracao_medida_s'],linhas,g
    else:
        warm=protocolo.get('aquecimento_comparacao') if nome.startswith('manual-') or nome in ['sem-cache','com-cache'] else 0
        if warm is None:raise ValueError('Aquecimento da comparacao nao declarado no protocolo')
        linhas=[r for r in h if float(r['inicio_s'])>=warm and float(r['fim_s'])<=fim] if warm else h
        duracao=fim-warm if warm else graficos.calcular_resumo(m,h,d['kubernetes'])['carga_observada_s']
        yield max(e['concorrencia_por_api'] for e in m['etapas']),duracao,linhas,{'aquecimento_s':warm,'inicio_s':0,'fim_s':fim}


def cpu_media(recursos,app,inicio,fim):
    vs=[float(r['cpu_m']) for r in recursos if not r.get('erro') and r.get('cpu_m') not in ['',None] and r['pod'].startswith(app+'-') and inicio<=float(r['tempo_s'])<fim]
    return float(np.mean(vs)) if vs else None


def analisar(raizes,saida,limite_ms=50,figuras=True):
    if not math.isfinite(limite_ms) or limite_ms<=0:raise ValueError('Patamar positivo e finito exigido')
    selecionadas,excluidas,fontes,protocolo,ambiente=selecionar(raizes)
    if not selecionadas:raise ValueError('Nenhuma repeticao valida; dados nao foram alterados')
    saida=Path(saida).resolve()
    if any(saida==Path(f['pasta']) or any(saida==t['pasta'] or t['pasta'] in saida.parents for t in selecionadas) for f in fontes):raise ValueError('Saida nao pode sobrescrever a coleta')
    if saida.exists():raise ValueError('Destino ja existe; escolha outro para preservar a analise anterior')
    saida.mkdir(parents=True,exist_ok=False)
    linhas=[];resumos=[];origens=[];janelas=[];pools=defaultdict(lambda:{'comparacao':[],'bruto':[],'duracao_s':0,'total':0,'falhas':0,'total_bruto':0,'falhas_brutas':0})
    assinaturas={};imagens={};dataset_hash=None;lacunas=[]
    from figuras_campanha import EscritorFiguras
    escritor=EscritorFiguras(saida,fontes,habilitado=figuras)
    try:
        for t in selecionadas:
            rep=t['registro'];esperados=[c for n in protocolo['somente'] for c in GRUPOS.get(n,[n])]
            if len(esperados)!=len(set(esperados)):raise ValueError('Cenarios duplicados no protocolo')
            registros={r['nome']:r for r in t['resultados']}
            if len(registros)!=len(t['resultados']) or set(registros)!=set(esperados):raise ValueError('Condicoes faltantes/duplicadas na repeticao')
            for nome in esperados:
                pasta,d=carregar_condicao(t,nome,registros[nome]);m=d['metadata']
                prov=m.get('proveniencia',{})
                for chave,valor in [('git_commit',ambiente.get('git_commit')),('sha256_scripts',ambiente.get('sha256_scripts'))]:
                    if prov.get(chave) is not None and valor is not None and prov[chave]!=valor:raise ValueError('Codigo do coletor mudou durante a campanha')
                marca=m.get('dataset',{}).get('sha256_cadastro')
                if not marca:raise ValueError('Dataset nao identificado')
                if dataset_hash is None:dataset_hash=marca
                elif dataset_hash!=marca:raise ValueError('Dataset de sensores diferente entre condicoes/repeticoes')
                ass=mesma_condicao(m,protocolo)
                if nome in assinaturas and assinaturas[nome]!=ass:raise ValueError('Carga/rota/duracao/recursos diferentes entre repeticoes: '+nome)
                assinaturas[nome]=ass
                for pod in m.get('ambiente',{}).get('cluster',{}).get('imagens_pods',[]):
                    for im in pod['imagens']:
                        if not im.get('id'):continue
                        tag=im['imagem'];anterior=imagens.setdefault(tag,im['id'])
                        if anterior!=im['id']:raise ValueError('Mesmo nome de imagem com IDs diferentes')
                origem={'campanha':str(t['raiz']),'repeticao':rep['repeticao'],'tentativa':rep['tentativa'],'cenario':nome,
                        'pasta_relativa':str(pasta.relative_to(t['raiz'])),'run_id':m['run_id'],
                        'sha256_arquivos':{n:sha(pasta/n) for n in BRUTOS if (pasta/n).exists()}}
                origens.append(origem)
                tempos=hpa_tempos(d,limite_ms) if nome=='hpa' else evento_tempos(d,limite_ms)
                resumos.append({**{k:origem[k] for k in ['repeticao','tentativa','cenario','run_id']},'tempos':tempos,'etapas':m['etapas'],'dataset':m.get('dataset'),'relogios':d['relogios']})
                for trabalhadores,duracao,amostras,janela in medidas(d,nome,protocolo):
                    bh=[r for r in d['http'] if r['etapa']==janela['etapa']] if nome=='base' else d['http']
                    st=graficos.estatisticas(amostras,duracao);bruto=graficos.estatisticas(bh,duracao)
                    row={'repeticao':rep['repeticao'],'tentativa':rep['tentativa'],'cenario':nome,'trabalhadores':trabalhadores,
                         'run_id':m['run_id'],'origem':str(pasta),'metodo':m['config'].get('metodo'),
                         'rota':m.get('dataset',{}).get('rotas',{}).get('alagamento') or m['config'].get('rota') or next((r['rota'] for r in d['http'] if r.get('rota')),None),
                         'semente':m['config'].get('semente'),'imagem':m.get('kubernetes_inicial',[{}])[0].get('imagem'),
                         'duracao_metrica_s':duracao,'aquecimento_s':janela['aquecimento_s'],
                         **st,'total_bruto':bruto['total'],'falhas_brutas':bruto['falhas'],
                         'fora_janela':len(bh)-len(amostras),'falhas_fora_janela':bruto['falhas']-st['falhas'],
                         'cpu_api_media_m':cpu_media(d['recursos'],'api-alagamento',janela['inicio_s']+janela['aquecimento_s'],janela['fim_s']),
                         'cpu_banco_media_m':cpu_media(d['recursos'],'banco',janela['inicio_s']+janela['aquecimento_s'],janela['fim_s']),
                         'ganho_medido':None,'fracao_serial_estimada':None}
                    linhas.append(row)
                    pool=pools[(nome,trabalhadores)]
                    pool['comparacao'].extend(float(r['duracao_ms']) for r in amostras if r['resultado']=='sucesso')
                    # Na base, o bruto do grupo e o seu degrau, sem duplicar toda a sequencia.
                    bh=[r for r in d['http'] if r['etapa']==janela['etapa']] if nome=='base' else d['http']
                    pool['bruto'].extend(float(r['duracao_ms']) for r in bh if r['resultado']=='sucesso')
                    pool['duracao_s']+=duracao;pool['total']+=st['total'];pool['falhas']+=st['falhas']
                    pool['total_bruto']+=len(bh);pool['falhas_brutas']+=sum(r['resultado']!='sucesso' for r in bh)
                d['aquecimento_analise_s']=protocolo['aquecimento_comparacao'] if nome.startswith('manual-') or nome in ['sem-cache','com-cache'] else 0
                for j in graficos.agregar(d['http'],max(m['observado_s'],max(float(r['fim_s']) for r in d['http'])),5):
                    janelas.append({**{k:origem[k] for k in ['repeticao','tentativa','cenario','run_id']},**j,'sem_novos_envios':j['inicio_s']>=graficos.fim_envios(m)})
                escritor.temporal(d,origem,limite_ms)
        for rep in {r['repeticao'] for r in linhas}:
            manual=[r for r in linhas if r['repeticao']==rep and r['cenario'].startswith('manual-')]
            base=next((r for r in manual if r['cenario']=='manual-1'),None)
            for r in manual:
                if base and mesma_condicao_por_nome(assinaturas,r['cenario'],'manual-1'):
                    ganho=r['sucessos_por_s']/base['sucessos_por_s'] if base['sucessos_por_s'] else None
                    r.update(ganho_medido=ganho,fracao_serial_estimada=fracao_serial(ganho,int(r['cenario'].split('-')[1])),
                             referencia_run_id=base['run_id'],referencia_repeticao=base['repeticao'])
        sinteses=[]
        for (nome,workers),pool in pools.items():
            grupo=[r for r in linhas if r['cenario']==nome and r['trabalhadores']==workers]
            campos=['sucessos_por_s','p50_ms','p95_ms','p99_ms','erros_percentual','cpu_api_media_m','cpu_banco_media_m','ganho_medido','fracao_serial_estimada']
            sinteses.append({'cenario':nome,'trabalhadores':workers,'repeticoes':len(grupo),
                'variacao':{k:variacao([r[k] for r in grupo]) for k in campos},
                'percentis_comparacao_agrupados':graficos.percentis(pool['comparacao']),
                'percentis_brutos_agrupados':graficos.percentis(pool['bruto']),
                **{k:v for k,v in pool.items() if k not in ['comparacao','bruto']},
                'erros_brutos_percentual':100*pool['falhas_brutas']/pool['total_bruto'] if pool['total_bruto'] else None})
        for n in ['manual-2','manual-4','manual-8']:
            if n in assinaturas and 'manual-1' in assinaturas:mesma_condicao_por_nome(assinaturas,n,'manual-1')
        if 'sem-cache' in assinaturas and 'com-cache' in assinaturas:mesma_condicao_por_nome(assinaturas,'sem-cache','com-cache')
        for f in fontes:
            if f['falhas_restauracao']:lacunas.append('Ha campanha com restauracao incompleta; tentativas dessa campanha nao integram a sintese')
        if not ambiente.get('host') or not ambiente.get('docker'):lacunas.append('Metadados de hardware/engine parciais; nao presumir capacidade exclusiva')
        n_esperado=max(ler(Path(f['pasta'])/'campanha.json')['config'].get('repeticoes',1) for f in fontes)
        completos={t['registro']['repeticao'] for t in selecionadas}==set(range(1,n_esperado+1))
        candidatos=graficos.detectar_saturacao([{**r,'api':'alagamento','completo':True} for r in linhas if r['cenario']=='base'])
        completo_seis=set(CENARIOS)-{'rolling-sem-prestop'}<=set(r['cenario'] for r in linhas)
        resultado={'versao':1,'tipo_evidencia':'simulado' if any(f['tipo_evidencia']=='simulado' for f in fontes) else 'coleta',
            'protocolo':protocolo,'ambiente':ambiente,'fontes':fontes,'repeticoes_validas':len(selecionadas),
            'repeticoes_excluidas':excluidas,'coleta_solicitada_completa':completos,'cobertura_seis_experimentos':completo_seis,
            'avisos':lacunas,'patamar_ms':limite_ms,'candidatos_base_nao_confirmados':candidatos,'por_repeticao':linhas,'sinteses':sinteses,'eventos':resumos,'janelas':janelas,
            'metodo':'Mediana/minimo/maximo das metricas por repeticao; percentis agrupados nas latencias brutas, metodo linear. Sem intervalo de confianca.'}
        escrever(saida,resultado,origens)
        escritor.comparacoes(linhas,sinteses)
    except Exception as erro:
        (saida/'estado-geracao.json').write_text(json.dumps({'status':'falhou','tipo_erro':type(erro).__name__}),encoding='utf-8')
        raise
    finally:escritor.fechar()
    (saida/'estado-geracao.json').write_text(json.dumps({'status':'concluido'}),encoding='utf-8')
    return resultado


def mesma_condicao_por_nome(assinaturas,a,b):
    if assinaturas[a]!=assinaturas[b]:raise ValueError('Comparacao exige mesma rota/carga/duracao/dataset/recursos: '+a+'/'+b)
    return True


def escrever(saida,r,origens):
    (saida/'resumo-campanha.json').write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    graficos.salvar_csv(saida/'repeticoes.csv',r['por_repeticao'])
    tabela=[]
    for s in r['sinteses']:
        tabela.append({'cenario':s['cenario'],'trabalhadores':s['trabalhadores'],'repeticoes':s['repeticoes'],
            'tentativas_brutas':s['total_bruto'],'falhas_brutas':s['falhas_brutas'],'erros_brutos_percentual':s['erros_brutos_percentual'],
            **{k+'_'+p:v[p] for k,v in s['variacao'].items() for p in ['n','mediana','minimo','maximo']},
            **{'agrupado_comparacao_'+k:v for k,v in s['percentis_comparacao_agrupados'].items()},
            **{'agrupado_bruto_'+k:v for k,v in s['percentis_brutos_agrupados'].items()}})
    graficos.salvar_csv(saida/'sinteses.csv',tabela)
    graficos.salvar_csv(saida/'janelas.csv',r['janelas'])
    tempos=[];timeline=[]
    for e in r['eventos']:
        origem={k:e[k] for k in ['repeticao','tentativa','cenario','run_id']}
        tempos.append({**origem,**{k:v for k,v in e['tempos'].items() if not isinstance(v,(dict,list))}})
        for evento in e['tempos'].get('linha_tempo',[]):timeline.append({**origem,**evento})
    graficos.salvar_csv(saida/'tempos.csv',tempos,sorted({k for row in tempos for k in row}))
    graficos.salvar_csv(saida/'linha-tempo.csv',timeline,sorted({k for row in timeline for k in row}) or ['repeticao','tentativa','cenario','evento','tempo_s','desejadas','prontas','cpu_percentual_request'])
    manifest={'versao':1,'fontes':r['fontes'],'origens':origens,'tipo_evidencia':r['tipo_evidencia']}
    (saida/'manifesto-geracao.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    texto=['# Analise da campanha — '+r['tipo_evidencia'].upper(),'',r['metodo'],'',
        'Cada linha abaixo e uma condicao/degrau de uma repeticao valida; tentativas excluidas permanecem identificadas. Dataset, seed, etapas e duracoes reais estao nos JSONs. Aquecimento e respostas fora da janela nao sao apagados do bruto. CPU e media por container em millicores; nao e percentual do request.','',
        '| Cenario | Rep./tent. | Run ID | Duracao medida s | Aquecimento s | Tentativas na janela | Falhas na janela | Falhas no bruto | Erros no bruto % | OK/s | P95 ms | Ganho pareado |',
        '|---|---|---|---|---|---|---|---|---|---|---|---|']
    def fmt(v):return '—' if v is None else f'{v:.4g}' if isinstance(v,float) else str(v)
    for d in r['por_repeticao']:
        pct=100*d['falhas_brutas']/d['total_bruto'] if d['total_bruto'] else None
        texto.append('| '+' | '.join([d['cenario'],f"{d['repeticao']}/{d['tentativa']}",d['run_id'],fmt(d['duracao_metrica_s']),fmt(d['aquecimento_s']),str(d['total']),str(d['falhas']),str(d['falhas_brutas']),graficos.formatar_percentual(pct),fmt(d['sucessos_por_s']),fmt(d['p95_ms']),fmt(d['ganho_medido'])])+' |')
    texto+=['','## Sintese entre repeticoes','','Mediana e faixa sao dispersao observada, nao intervalo de confianca. A mediana dos P95 por execucao e distinta do P95 agrupado das amostras. Percentis nao sao calculados pela media de janelas.','',
        '| Cenario | Trabalhadores | n | Mediana P95 por execucao ms | Faixa P95 ms | P95 agrupado comparacao ms | Falhas brutas / tentativas | Erros brutos % |','|---|---|---|---|---|---|---|---|']
    for d in r['sinteses']:
        v=d['variacao']['p95_ms'];texto.append('| '+' | '.join([d['cenario'],str(d['trabalhadores']),str(v['n']),fmt(v['mediana']),fmt(v['minimo'])+' a '+fmt(v['maximo']),fmt(d['percentis_comparacao_agrupados']['p95_ms']),f"{d['falhas_brutas']}/{d['total_bruto']}",graficos.formatar_percentual(d['erros_brutos_percentual'])])+' |')
    texto+=['','## Interpretacao e limites','',
        'S(N) = OK/s(N) / OK/s(1) usa a referencia da mesma repeticao, rota, carga e janela. A fracao serial de Amdahl e um ajuste ilustrativo, nao tempo medido do banco. Regressao e ganhos fora do modelo nao sao forcados a uma fracao em [0,1]. Ausencia da referencia deixa o ganho indisponivel.',
        '',f"Repeticoes validas: {r['repeticoes_validas']}. Coleta solicitada completa: {r['coleta_solicitada_completa']}. Cobertura dos seis experimentos: {r['cobertura_seis_experimentos']}. Uma coleta simulada nunca comprova capacidade ou escala do cluster.",
        '', 'Recuperacao ausente/nao aplicavel permanece nula, nunca zero. O P95 aceitavel usa o patamar declarado de '+str(r['patamar_ms'])+' ms; prontidao e decisao sao eventos diferentes. Os arquivos de eventos preservam os instantes e sua origem.',
        '', 'POSTs acumulam dados; nao inferir isolamento do efeito do banco ou do gerador apenas pelo ganho. CPU ausente nao vira zero. Coexistencia por versao indica intervalos de respostas intercalados, nao sincronizacao exata de pods. Janelas com menos de 100 sucessos recebem sinalizacao; percentis sem amostras ficam ausentes.',
        '', 'Saidas: repeticoes.csv, sinteses.csv, resumo-campanha.json, manifesto-geracao.json, figuras e relatorio-campanha.pdf (quando habilitados). O manifesto liga cada run ID aos hashes dos arquivos originais.',
        '', '## Tentativas excluidas','', '```json',json.dumps(r['repeticoes_excluidas'],ensure_ascii=False,indent=2),'```','', '## Avisos','',*r['avisos'],'']
    (saida/'README.md').write_text('\n'.join(texto),encoding='utf-8')


def publicar(raizes,destino,limite_ms=50,figuras=True):
    """Exporta todos os brutos permitidos, inclusive tentativas excluidas, sem reescreve-los."""
    import shutil
    _,_,fontes,_,_=selecionar(raizes)
    destino=Path(destino).resolve()
    destino.mkdir(parents=True,exist_ok=False)
    manifest={'versao':1,'campanhas':[],'arquivos':[]}
    for i,fonte in enumerate(fontes,1):
        origem=Path(fonte['pasta']);nome='campanha-'+str(i);pasta=destino/nome;pasta.mkdir()
        c=ler(origem/'campanha.json')
        permitidos=['campanha.json','ambiente.json','estado-final.json']
        for r in c['repeticoes']:
            for n in ['repeticao.json','dataset-cache.json','hpa-config.json','recuperacao.csv']:permitidos.append(str(Path(r['pasta'])/n))
        for r in c['resultados']:
            if r['nome'] not in CENARIOS+['preparacao']:raise ValueError('Cenario desconhecido na publicacao')
            for n in BRUTOS:permitidos.append(str(Path(r['pasta'])/n))
        for relativo in sorted(set(permitidos)):
            src=caminho(origem,relativo)
            if not src.exists():continue
            if not src.is_file():raise ValueError('Bruto esperado como arquivo')
            out=caminho(pasta,relativo);out.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,out)
            digest=sha(src)
            if sha(out)!=digest:raise ValueError('Arquivo copiado divergiu')
            manifest['arquivos'].append({'origem':str(src),'copia':str(out.relative_to(destino)),'sha256':digest})
        manifest['campanhas'].append({'origem':str(origem),'pasta':nome})
    (destino/'manifesto-publicacao.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    analisar([destino],destino/'analise',limite_ms,figuras)
    return destino


def auditar(raizes):
    selecionadas,excluidas,fontes,protocolo,_=selecionar(raizes)
    registros=[]
    for t in selecionadas:
        esperados={c for n in protocolo['somente'] for c in GRUPOS.get(n,[n])}
        if {r['nome'] for r in t['resultados']}!=esperados:raise ValueError('Condicoes faltantes na auditoria')
        for r in t['resultados']:
            pasta,d=carregar_condicao(t,r['nome'],r)
            registros.append({'pasta':str(pasta),'repeticao':t['registro']['repeticao'],
                              'tentativa':t['registro']['tentativa'],'cenario':r['nome'],'relogios':d['relogios']})
    return {'repeticoes_validas':len(selecionadas),'excluidas':excluidas,'condicoes':registros,'fontes':fontes}
