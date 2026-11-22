"""Tabelas e graficos da Etapa 5, derivados dos CSVs e dos eventos reais."""
import argparse
import csv
from collections import Counter
from datetime import datetime
import json
import math
import re
from pathlib import Path
import shutil

import numpy as np
import graficos


def ler(p):return json.loads(p.read_text(encoding='utf-8'))
def jsonl(p):return [json.loads(s) for s in p.read_text().splitlines() if s.strip()] if p.exists() else []
def n(v,c=2):return '-' if v is None else f'{v:.{c}f}'.replace('.',',')

def fracao_serial(ganho,replicas):
    if replicas<=1 or ganho is None or ganho<=0:return None
    s=(1/ganho-1/replicas)/(1-1/replicas)
    return s if 0<=s<=1 else None


def conferir_relogios(metadata,serie):
    inicio=metadata.get('inicio_carga_utc');fim=metadata.get('fim_utc')
    parede=(datetime.fromisoformat(fim.replace('Z','+00:00'))-datetime.fromisoformat(inicio.replace('Z','+00:00'))).total_seconds() if inicio and fim else None
    observado=metadata.get('observado_s')
    desvios=[abs(float(r['desvio_relogio_s'])) for r in serie if r.get('desvio_relogio_s') not in ('',None)]
    diferenca=abs(parede-observado) if parede is not None and observado is not None else None
    return {'utc_decorrido_s':parede,'monotonico_decorrido_s':observado,'diferenca_s':diferenca,
            'desvio_http_max_s':max(desvios) if desvios else None,
            'valido':diferenca is not None and diferenca<=1 and (not desvios or max(desvios)<=1),
            'criterio':'Diferenca UTC/monotonico e desvio das ancoras HTTP ate 1 s. Pausa/suspensao ou ajuste de relogio exigem nova execucao.'}

def auditar(pasta):
    resultados={}
    for sub in sorted(pasta.iterdir()):
        if not sub.is_dir() or not (sub/'execucao.json').exists():continue
        m=ler(sub/'execucao.json')
        if not (sub/'serie-segundos.csv').exists():
            resultados[sub.name]={'valido':False,'erro':'Sem serie temporal finalizada'};continue
        with (sub/'serie-segundos.csv').open() as f:resultados[sub.name]=conferir_relogios(m,list(csv.DictReader(f)))
    return resultados


def recuperar_patamar(http,inicio,limite_ms,janela=5,minimo=20):
    """Dois intervalos completos, consecutivos, sem falhas, P95 <= limite; ausencias nao viram zero."""
    if not http:return None
    fim=max(float(r['fim_s']) for r in http)
    primeira=math.ceil(inicio/janela)*janela
    consecutivas=0
    for t in range(primeira,int(fim)-janela+1,janela):
        linhas=[r for r in http if t<=float(r['fim_s'])<t+janela]
        ok=[float(r['duracao_ms']) for r in linhas if r['resultado']=='sucesso']
        bom=len(ok)>=minimo and len(ok)==len(linhas) and graficos.percentis(ok)['p95_ms']<=limite_ms
        consecutivas=consecutivas+1 if bom else 0
        if consecutivas>=2:return t+janela
    return None


def carregar(pasta,descartar=0):
    m,h,k=graficos.ler_resultados(pasta);duracao=sum(e['duracao_s'] for e in m['etapas'] if e['concorrencia_por_api'])
    fim=min(duracao,m.get('fim_http_s',duracao))
    if descartar:
        medidas=[r for r in h if descartar<=float(r['inicio_s']) and float(r['fim_s'])<=fim]
        tempo_medido=max(0,fim-descartar)
    else:
        # Em falhas/rollout/HPA, contar tambem respostas que terminam apos o fim
        # dos novos envios; excluir uma delas poderia ocultar timeout ou erro.
        medidas=h
        tempo_medido=max(fim,max((float(r['fim_s']) for r in h),default=0))
    stats={**graficos.estatisticas(medidas,tempo_medido),'total_bruto':len(h),
           'fora_janela_comparacao':len(h)-len(medidas),'duracao_metrica_s':tempo_medido}
    recursos=graficos.ler_recursos(pasta)
    for app,chave in [('banco','cpu_banco_media_m'),('api-alagamento','cpu_api_media_m'),('aps-gateway','cpu_gateway_media_m')]:
        vs=[float(r['cpu_m']) for r in recursos if not r['erro'] and r['cpu_m']!='' and r['pod'].startswith(app+'-') and descartar<=float(r['tempo_s'])<=fim]
        stats[chave]=float(np.mean(vs)) if vs else None
    eventos=jsonl(pasta/'eventos.jsonl')
    origem=next((e['origem_monotonico_s'] for e in eventos if e['evento']=='inicio_carga'),None)
    if origem is None:raise ValueError('Falta sincronizacao do orquestrador: '+str(pasta))
    with (pasta/'serie-segundos.csv').open() as f:relogios=conferir_relogios(m,list(csv.DictReader(f)))
    return {'metadata':m,'http':h,'kubernetes':k,'stats':stats,'observacoes':jsonl(pasta/'observacoes.jsonl'),'relogios':relogios,
            'eventos':eventos,'origem':origem}


def evento_tempos(d,limite_ms):
    origem=d['origem'];eventos=[{**e,'tempo_s':e['monotonico_s']-origem} for e in d['eventos']]
    acao=next((e for e in eventos if e['evento']=='inicio_acao'),None)
    if not acao:return {'eventos':eventos}
    t=acao['tempo_s'];antes=next((o for o in d['observacoes'] if not o.get('erro')),None)
    uids={p['uid'] for p in antes['pods']} if antes else set()
    novo=next((o for o in d['observacoes'] if not o.get('erro') and o['monotonico_s']-origem>=t and
               any(p['uid'] not in uids and p['pronto'] and not p['apagando'] for p in o['pods'])),None)
    substituto=novo['monotonico_s']-origem-t if novo else None
    pronto=next((e for e in eventos if e['evento']=='substituto_pronto'),None)
    if pronto:substituto=pronto['tempo_s']-t
    normal=recuperar_patamar(d['http'],t,limite_ms)
    versoes={v:{'primeira_s':min(float(r['fim_s']) for r in d['http'] if r.get('versao')==v),
                'ultima_s':max(float(r['fim_s']) for r in d['http'] if r.get('versao')==v)}
             for v in {r['versao'] for r in d['http'] if r.get('versao')}}
    coexistiu=len(versoes)>=2 and max(v['primeira_s'] for v in versoes.values())<min(v['ultima_s'] for v in versoes.values())
    antes_evento=[r for r in d['http'] if max(0,t-15)<=float(r['inicio_s']) and float(r['fim_s'])<t]
    depois=[r for r in d['http'] if float(r['fim_s'])>=t]
    degradou=any(w['falhas'] or (w['sucessos']>=20 and w['p95_ms'] is not None and w['p95_ms']>limite_ms)
                 for w in graficos.agregar(depois,max(float(r['fim_s']) for r in d['http']),5) if w['fim_s']>t)
    return {'eventos':eventos,'inicio_acao_s':t,'ate_substituto_pronto_s':substituto,
            'ate_patamar_normal_s':normal-t if normal is not None else None,'patamar_ms':limite_ms,
            'degradacao_apos_evento':degradou,'versoes':versoes,'coexistencia_observada':coexistiu,
            'antes_evento':graficos.estatisticas(antes_evento,15),'falhas_apos_evento':sum(r['resultado']!='sucesso' for r in depois)}


def hpa_tempos(d,limite_ms):
    inicio=datetime.fromisoformat(d['metadata']['inicio_carga_utc'].replace('Z','+00:00'))
    obs=[o for o in d['observacoes'] if not o.get('erro')]
    eventos={}
    for o in obs:
        for e in o['eventos_hpa']:
            if not e['hora']:continue
            hora=datetime.fromisoformat(e['hora'].replace('Z','+00:00'))
            if hora>=inicio:eventos[e['hora']]=e
    primeira=min(eventos) if eventos else None
    prontos=next((o for o in obs if o['prontas']>2),None)
    m=d['metadata'];fim_envios=sum(e['duracao_s'] for e in m['etapas'] if e['concorrencia_por_api'])
    reducao=next((o for o in obs if o['monotonico_s']-d['origem']>=fim_envios and o['desejadas']<max([p['desejadas'] for p in obs if p['monotonico_s']<o['monotonico_s']] or [2])),None)
    t_decisao=(datetime.fromisoformat(primeira.replace('Z','+00:00'))-inicio).total_seconds() if primeira else None
    janelas=graficos.agregar(d['http'],m['observado_s'],5)
    degradadas=[w for w in janelas if w['falhas'] or
                (w['sucessos']>=20 and w['p95_ms'] is not None and w['p95_ms']>limite_ms)]
    primeira_degradacao=degradadas[0]['fim_s'] if degradadas else None
    normal=recuperar_patamar(d['http'],max(t_decisao or 0,primeira_degradacao),limite_ms) if primeira_degradacao is not None else None
    def linha(nome,t,hora=None):
        if t is None:return {'evento':nome,'tempo_s':None,'hora_utc':hora,'replicas':None,'cpu_percentual_request':None,'p95_ms':None}
        decisao=re.search(r'New size:\s*(\d+)',(eventos.get(primeira) or {}).get('mensagem','')) if nome=='primeira_decisao' else None
        tamanho=int(decisao.group(1)) if decisao else 0
        o=next((o for o in obs if o['monotonico_s']-d['origem']>=t and o['desejadas']>=tamanho),obs[-1] if obs else {})
        metricas=(o.get('hpa') or {}).get('currentMetrics',[])
        cpu=next((m['resource'].get('current',{}).get('averageUtilization') for m in metricas if m.get('resource',{}).get('name')=='cpu'),None)
        lat=[float(r['duracao_ms']) for r in d['http'] if max(0,t-5)<=float(r['fim_s'])<t and r['resultado']=='sucesso']
        return {'evento':nome,'tempo_s':t,'hora_utc':hora or o.get('hora_utc'),'hora_amostra_utc':o.get('hora_utc'),'replicas':o.get('prontas'),
                'desejadas':o.get('desejadas'),'cpu_percentual_request':cpu,'p95_ms':graficos.percentis(lat)['p95_ms']}
    linha_tempo=[linha('inicio_carga',0,m['inicio_carga_utc']),linha('primeira_decisao',t_decisao,primeira),
                 linha('novos_pods_prontos',prontos['monotonico_s']-d['origem'] if prontos else None),
                 linha('patamar_aceitavel',normal),linha('fim_envios',fim_envios),
                 linha('primeira_reducao',reducao['monotonico_s']-d['origem'] if reducao else None)]
    return {'inicio_carga_utc':m['inicio_carga_utc'],'primeira_decisao':eventos.get(primeira),
            'primeira_decisao_s':t_decisao,'primeiros_novos_prontos_s':prontos['monotonico_s']-d['origem'] if prontos else None,
            'primeiros_novos_prontos_utc':prontos['hora_utc'] if prontos else None,'patamar_aceitavel_s':normal,
            'houve_degradacao':bool(degradadas),'primeira_degradacao_fim_s':primeira_degradacao,
            'fim_envios_s':fim_envios,'primeira_reducao_s':reducao['monotonico_s']-d['origem'] if reducao else None,
            'replicas_max_desejadas':max([o['desejadas'] for o in obs] or [0]),'replicas_max_prontas':max([o['prontas'] for o in obs] or [0]),
            'linha_tempo':linha_tempo,
            'criterio':f'P95 <= {limite_ms} ms, >=20 sucessos, nenhum erro, em duas janelas consecutivas de 5 s. Nao comprova recuperacao se nao houve degradacao previa.'}


def grafico_temporal(plt,pasta,d,limite_ms):
    duracao=d['metadata']['observado_s'];j=graficos.agregar(d['http'],duracao,5)
    ts=[(w['inicio_s']+w['fim_s'])/2 for w in j]
    fig,axs=plt.subplots(5,1,figsize=(11,10),sharex=True,constrained_layout=True)
    axs[0].plot(ts,[w['p95_ms'] if w['p95_ms'] is not None else np.nan for w in j],label='P95 de sucessos / 5 s')
    pequenas=[i for i,w in enumerate(j) if 0<w['sucessos']<20]
    if pequenas:
        axs[0].plot([ts[i] for i in pequenas],[j[i]['p95_ms'] for i in pequenas],
                    'x',color='black',ms=4,label='Menos de 20 sucessos')
    axs[0].axhline(limite_ms,color='gray',ls=':',label='Patamar declarado');axs[0].set_ylabel('Latência (ms)');axs[0].legend(fontsize=7)
    axs[1].plot(ts,[w['sucessos_por_s'] for w in j],label='Sucessos/s');axs[1].plot(ts,[w['falhas_por_s'] for w in j],label='Falhas/s');axs[1].set_ylabel('Respostas/s');axs[1].legend(fontsize=7)
    axs[2].plot(ts,[w['erros_percentual'] if w['erros_percentual'] is not None else np.nan for w in j]);axs[2].set_ylabel('Erros (%)')
    axs[2].set_ylim(0,max(1,1.1*max([w['erros_percentual'] for w in j if w['erros_percentual'] is not None] or [0])))
    obs=[o for o in d['observacoes'] if not o.get('erro')]
    for campo in ['desejadas','prontas']:axs[3].step([o['monotonico_s']-d['origem'] for o in obs],[o[campo] for o in obs],where='post',label=campo)
    carga_planejada=[];t=0
    for e in d['metadata']['etapas']:
        carga_planejada.extend([(t,e['concorrencia_por_api']),(t+e['duracao_s'],e['concorrencia_por_api'])]);t+=e['duracao_s']
    axs[3].plot([v[0] for v in carga_planejada],[v[1] for v in carga_planejada],color='gray',ls=':',label='trabalhadores');axs[3].set_ylabel('Quantidade');axs[3].legend(fontsize=7,ncol=3)
    versoes=sorted({r['versao'] for r in d['http'] if r.get('versao')})
    for v in versoes:
        axs[4].plot(ts,[sum(r.get('versao')==v and w['inicio_s']<=float(r['fim_s'])<w['fim_s'] for r in d['http'])/(w['fim_s']-w['inicio_s']) for w in j],label=v)
    axs[4].set_ylabel('Respostas/s\npor versão');axs[4].legend(fontsize=7,ncol=3);axs[4].set_xlabel('Segundos desde o início da carga')
    for i,e in enumerate(e for e in d['eventos'] if e['evento'] in ['inicio_acao','substituto_pronto','rollout_pronto','uncordon']):
        x=e['monotonico_s']-d['origem']
        for ax in axs:ax.axvline(x,color='black',lw=.8,ls='--',alpha=.6)
        axs[0].annotate(e['evento'],(x,1),xycoords=('data','axes fraction'),xytext=(2,-11-(i%3)*11),textcoords='offset points',fontsize=6)
    if pasta.name=='hpa':
        axs[4].clear()
        cpus=[next((m['resource'].get('current',{}).get('averageUtilization') for m in
                    (o.get('hpa') or {}).get('currentMetrics',[]) if m.get('resource',{}).get('name')=='cpu'),None) for o in obs]
        axs[4].plot([o['monotonico_s']-d['origem'] for o in obs],[v if v is not None else np.nan for v in cpus],label='CPU média / request')
        axs[4].axhline(60,ls=':',color='gray',label='Alvo 60%');axs[4].set_ylabel('CPU (% request)');axs[4].legend(fontsize=7)
        axs[4].set_xlabel('Segundos desde o início da carga')
        h=hpa_tempos(d,limite_ms)
        for i,(x,label) in enumerate([(h['primeira_decisao_s'],'1ª decisão HPA'),(h['primeiros_novos_prontos_s'],'novos pods prontos'),(h['fim_envios_s'],'fim dos envios')]):
            if x is not None:
                for ax in axs:ax.axvline(x,color='purple',ls='--',alpha=.6,lw=.8)
                axs[3].annotate(label,(x,1),xycoords=('data','axes fraction'),xytext=(2,-11-i*12),textcoords='offset points',fontsize=6)
    else:
        fim_envios=sum(e['duracao_s'] for e in d['metadata']['etapas'] if e['concorrencia_por_api'])
        for ax in axs:ax.axvline(fim_envios,color='gray',ls=':',lw=.8)
        axs[1].annotate('fim dos envios',(fim_envios,1),xycoords=('data','axes fraction'),xytext=(-3,-10),
                        textcoords='offset points',fontsize=6,ha='right')
    for ax in axs:ax.grid(alpha=.2)
    fig.suptitle('Etapa 5 | '+pasta.name+' | dados reais; janelas sem amostras não têm percentis',fontsize=11)
    fig.savefig(pasta/'experimento.png',dpi=140);plt.close(fig)


def analisar(pasta,limite_ms=50):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    campanha=ler(pasta/'campanha.json');dados={}
    for r in campanha['resultados']:
        nome=r['nome']
        if nome=='preparacao':continue
        d=carregar(pasta/nome,5 if nome.startswith('manual-') or nome in ['sem-cache','com-cache'] else 0)
        if not d['relogios']['valido']:
            raise ValueError('Relogios inconsistentes; repetir cenario '+nome+': '+str(d['relogios']))
        d['tempos']=hpa_tempos(d,limite_ms) if nome=='hpa' else evento_tempos(d,limite_ms)
        salvar={k:d[k] for k in ['stats','tempos','relogios']};(pasta/nome/'analise.json').write_text(json.dumps(salvar,ensure_ascii=False,indent=2))
        grafico_temporal(plt,pasta/nome,d,limite_ms);dados[nome]=d
    manual=[]
    for replicas in [1,2,4,8]:
        d=dados.get('manual-'+str(replicas))
        if d:
            base=dados.get('manual-1',{}).get('stats',{}).get('sucessos_por_s');g=d['stats']['sucessos_por_s']/base if base else None
            manual.append({'replicas':replicas,**d['stats'],'ganho_medido':g,'ganho_ideal':replicas,'fracao_serial_estimada':fracao_serial(g,replicas)})
    if manual:
        fig,axs=plt.subplots(1,3,figsize=(13,4),constrained_layout=True)
        xs=[d['replicas'] for d in manual]
        axs[0].plot(xs,[d['sucessos_por_s'] for d in manual],'o-');axs[0].set_ylabel('Sucessos/s')
        for p in ['p50_ms','p95_ms','p99_ms']:axs[1].plot(xs,[d[p] for d in manual],'o-',label=p)
        axs[1].set_ylabel('Latência (ms)');axs[1].legend()
        axs[2].plot(xs,[d['ganho_medido'] for d in manual],'o-',label='Medido');axs[2].plot(xs,xs,'--',label='Ideal');axs[2].set_ylabel('Ganho sobre 1 réplica');axs[2].legend()
        for ax in axs:ax.set_xlabel('Réplicas');ax.set_xticks(xs);ax.grid(alpha=.2)
        fig.suptitle('Mesma carga; HPA removido; primeiros 5 s descartados');fig.savefig(pasta/'escala-manual.png',dpi=150);plt.close(fig)
    if all(n0 in dados for n0 in ['sem-cache','com-cache']):
        fig,axs=plt.subplots(1,3,figsize=(11,4),constrained_layout=True)
        for ax,campo,titulo in zip(axs,['sucessos_por_s','p95_ms','cpu_banco_media_m'],['Sucessos/s','P95 (ms)','CPU banco (m)']):
            ax.bar(['Sem cache','Com cache'],[dados[n0]['stats'][campo] if dados[n0]['stats'][campo] is not None else np.nan for n0 in ['sem-cache','com-cache']]);ax.set_title(titulo);ax.grid(axis='y',alpha=.2)
        fig.suptitle('Mesmo cadastro e concorrência; TTL 15 s; 5 s iniciais descartados');fig.savefig(pasta/'comparacao-cache.png',dpi=150);plt.close(fig)
    resumo={'manual':manual,**{nome:{'stats':d['stats'],'tempos':d['tempos']} for nome,d in dados.items()},'patamar_ms':limite_ms}
    (pasta/'resumo-experimentos.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2,allow_nan=False))
    texto=['# Etapa 5 - experimentos reais','','Consulte `campanha.json`, `ambiente.json`, `comandos.jsonl` e os CSVs de cada cenário. Horários são UTC; durações usam relógio monotônico. Gerador e os dois clusters compartilham a máquina. A referência direta é a execução `manual-1` deste laboratório, pois a topologia/banco diferem da Etapa 4.','',
           'Escala/cache: primeiros 5 s e respostas que cruzam o fim da janela ficam apenas no bruto. Resiliência, rollout e HPA: todas as tentativas contam, inclusive respostas tardias; a vazão inclui a drenagem final, excluindo a pausa sem novos envios. O JSON informa a duração usada e o total bruto.','','## 5.1 Escala manual','','Hipótese: mais réplicas podem dividir o trabalho, mas banco, gateway e host compartilhados limitam o ganho. Procedimento: mesma concorrência/duração em 1, 2, 4 e 8 réplicas, HPA da API removido; 5 s de aquecimento descartados. Cada configuração tem uma execução; não estimar intervalo de confiança.','','| Réplicas | OK/s | P50 ms | P95 ms | Erros % | Ganho | Ideal | s estimado |','| --- | --- | --- | --- | --- | --- | --- | --- |']
    for d in manual:texto.append('| '+' | '.join([str(d['replicas']),n(d['sucessos_por_s']),n(d['p50_ms']),n(d['p95_ms']),n(d['erros_percentual']),n(d['ganho_medido']),str(d['replicas']),n(d['fracao_serial_estimada'],3)])+' |')
    texto+=['','[Gráfico de ganho e latência](escala-manual.png). `s=(1/G-1/N)/(1-1/N)` é ajuste ilustrativo da lei de Amdahl; células vazias indicam estimativa fora de [0,1], que não deve ser forçada. Disputa, fila e variação violam o modelo ideal. Compare recursos.csv antes de atribuir o gargalo.']
    if manual:
        ultimo=manual[-1]
        texto+=['',f"Análise medida: com {ultimo['replicas']} réplicas, o ganho foi {n(ultimo['ganho_medido'])}x frente ao ideal {ultimo['replicas']}x. O ganho {'ficou abaixo' if (ultimo['ganho_medido'] or 0)<ultimo['replicas'] else 'atingiu/superou'} o ideal neste ensaio. Mais réplicas não implicam benefício proporcional quando outro recurso limita. CPU média registrada no último tamanho: banco {n(ultimo['cpu_banco_media_m'])}m, gateway {n(ultimo['cpu_gateway_media_m'])}m; os CSVs mostram a evolução durante a carga. Não atribuir toda a diferença à fração serial do modelo sem avaliar concorrência fixa, variação e overhead do host."]
    for nome,d in dados.items():
        if nome.startswith('manual-'):continue
        s=d['stats'];t=d['tempos']
        arquivo_http='http.csv' if (pasta/nome/'http.csv').exists() else 'http.csv.gz'
        texto+=['','## '+nome,'',f"Total: {s['total']} tentativas; {s['falhas']} falhas; {n(s['sucessos_por_s'])} OK/s; P95 {n(s['p95_ms'])} ms; erros {n(s['erros_percentual'])}%.",
                '',f'[Gráfico com eventos]({nome}/experimento.png) · [Análise e tempos]({nome}/analise.json) · [CSV original]({nome}/{arquivo_http})','']
        if nome=='hpa':
            texto+=[f"Hipótese: a rampa aciona o HPA por CPU; novas réplicas demoram a ficar prontas e a latência pode não melhorar se o banco/gateway limitar. Rampa 1 até a concorrência configurada em 120 s, patamar 120 s e 180 s sem novos envios. HPA original: mínimo 2/máximo 10; sobe até 1 pod/30 s e redução com janela de 120 s.",
                    '', '| Evento | Instante após início s |','| --- | --- |',f"| Primeira decisão SuccessfulRescale | {n(t['primeira_decisao_s'])} |",f"| Primeiros novos pods prontos | {n(t['primeiros_novos_prontos_s'])} |",f"| Patamar P95 aceitável observado | {n(t['patamar_aceitavel_s'])} |",f"| Fim dos envios | {n(t['fim_envios_s'])} |",f"| Primeira redução observada | {n(t['primeira_reducao_s'])} |",'',f"Máximo: {t['replicas_max_desejadas']} desejadas / {t['replicas_max_prontas']} prontas. {t['criterio']}"]
            if not t['houve_degradacao']:
                texto+=['','O P95 não ultrapassou o patamar declarado nas janelas avaliadas. Assim, não há um evento de retorno à normalidade: essa linha é não aplicável, em vez de receber um tempo zero inventado.']
            elif t['patamar_aceitavel_s'] is None:
                texto+=['','Houve degradação, mas não foi observado retorno ao patamar no intervalo medido; a ausência de recuperação é um resultado do experimento.']
        elif nome in ['sem-cache','com-cache']:
            texto += [f"Hipótese: o cache reduz consultas ao banco, com possível ganho de vazão/latência. Mesma lista de sensores, um pod, mesma carga/duração, primeiros 5 s descartados. REDIS_URL vazio desativa o cache; depois remove-se o override e volta o Redis original, TTL 15 s. Checksum do cadastro em dataset-cache.json. CPU média do banco: {n(s['cpu_banco_media_m'])}m."]
        else:
            hipotese='Um segundo worker recebe o substituto durante manutenção; dependências com volume local permanecem no nó de apoio.' if nome=='node-drenado' else 'O Deployment recria o pod e o Service só admite o substituto após readiness.' if nome=='pod-apagado' else 'maxUnavailable=0 e maxSurge=1 permitem troca sob carga; as versões devem coexistir. preStop aguarda 5 s, exceto no ensaio sem hook.'
            texto += ['Hipótese: '+hipotese,'',f"Procedimento: dois pods e dois trabalhadores por 150 s (resiliência) ou 120 s (troca); ação após 20 s. Substituto pronto observado em {n(t.get('ate_substituto_pronto_s'))} s após a ação; patamar P95 <= {limite_ms} ms em {n(t.get('ate_patamar_normal_s'))} s, exigindo duas janelas de 5 s, >=20 sucessos/janela e nenhum erro. Medições de prontidão são limites superiores dados pelo polling.",
                      '',f"Degradação após evento: {t.get('degradacao_apos_evento')}. Coexistência observada: {t.get('coexistencia_observada')}. Contagem por versão: {s['por_versao']}. Se não houve degradação, o tempo de patamar indica confirmação de estabilidade, não indisponibilidade."]
    texto+=['','## Restauração e limites','','O runner restaura o template, número inicial de réplicas e HPA; descordona o nó mesmo em falha/interrupção. Confira estado-final.json e falhas_restauracao em campanha.json. O cluster Docker Desktop original não é alterado. Os volumes do laboratório estão no nó de apoio e não são armazenamento compartilhado/HA; não se testou falha do control-plane/banco.','', 'Os arquivos brutos são preservados, inclusive falhas. Nenhum resultado ausente é substituído por zero. A revisão crítica deve explicar dados contrários à hipótese, em vez de esperar ganho ideal por definição.','']
    if all(k in dados for k in ['sem-cache','com-cache']):
        sem=dados['sem-cache']['stats'];com=dados['com-cache']['stats']
        ganho=com['sucessos_por_s']/sem['sucessos_por_s'] if sem['sucessos_por_s'] else None
        texto+=['## Comparação medida do cache','',f"Vazão com/sem: {n(ganho)}x. P95: {n(sem['p95_ms'])} -> {n(com['p95_ms'])} ms. CPU média do banco: {n(sem['cpu_banco_media_m'])} -> {n(com['cpu_banco_media_m'])}m. O resultado {'mostrou aumento de vazão' if ganho is not None and ganho>1 else 'não mostrou aumento de vazão'}. A redução de consultas ao banco pode aliviar CPU sem aumentar a vazão quando o gargalo muda para API, gateway ou gerador; observe os recursos e o mesmo checksum de dados.",'','[Comparação gráfica](comparacao-cache.png)','']
    (pasta/'README.md').write_text('\n'.join(texto))
    return resumo


def publicar(pasta,destino):
    """Exporta apenas evidencias conhecidas; nunca copia kubeconfig ou arquivos de ambiente."""
    destino.mkdir(parents=True,exist_ok=False)
    permitidos={'preparacao','manual-1','manual-2','manual-4','manual-8','hpa','pod-apagado','node-drenado',
                'rolling-update','rollout-undo','rolling-sem-prestop','sem-cache','com-cache'}
    for nome in ['README.md','campanha.json','ambiente.json','comandos.jsonl','dataset-cache.json',
                 'estado-final.json','hpa-config.json','resumo-experimentos.json','escala-manual.png','comparacao-cache.png']:
        src=pasta/nome
        if src.is_file() and not src.is_symlink():shutil.copy2(src,destino/nome)
    for resultado in ler(pasta/'campanha.json')['resultados']:
        nome=resultado['nome']
        if nome not in permitidos:raise ValueError('Cenario desconhecido na publicacao')
        graficos.publicar(pasta/nome,destino/nome)
        for arquivo in ['experimento.png','analise.json','relogios.json','eventos.jsonl','observacoes.jsonl','drain.txt','rollout-history.txt']:
            src=pasta/nome/arquivo
            if src.is_file() and not src.is_symlink():shutil.copy2(src,destino/nome/arquivo)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pasta',type=Path);p.add_argument('--p95-aceitavel-ms',type=float,default=50)
    p.add_argument('--publicar',type=Path,help='Destino novo para evidencias selecionadas, sem credenciais.')
    p.add_argument('--auditar',action='store_true',help='Somente confere relogios de cada cenario; nao gera graficos.')
    a=p.parse_args()
    if not math.isfinite(a.p95_aceitavel_ms) or a.p95_aceitavel_ms<=0:p.error('Patamar deve ser positivo e finito.')
    if a.auditar:
        print(json.dumps(auditar(a.pasta),ensure_ascii=False,indent=2))
    else:
        analisar(a.pasta,a.p95_aceitavel_ms)
        if a.publicar:publicar(a.pasta,a.publicar)
