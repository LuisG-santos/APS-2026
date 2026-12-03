"""Reune cenarios validos de uma campanha e suas repeticoes, sem alterar os originais."""
import argparse
import csv
import gzip
import hashlib
import json
from pathlib import Path
import shutil
from datetime import datetime,timezone

import analisar_etapa5 as analise
import graficos

CENARIOS=['manual-1','manual-2','manual-4','manual-8','hpa','pod-apagado','node-drenado',
          'rolling-update','rollout-undo','rolling-sem-prestop','sem-cache','com-cache']
EXTRAS=['eventos.jsonl','observacoes.jsonl','relogios.json','drain.txt','rollout-history.txt']

def sha_http(pasta):
    arquivo=pasta/'http.csv'
    if arquivo.exists():abrir=open
    else:arquivo=pasta/'http.csv.gz';abrir=gzip.open
    h=hashlib.sha256()
    with abrir(arquivo,'rb') as f:
        for parte in iter(lambda:f.read(1024**2),b''):h.update(parte)
    return h.hexdigest()


def selecionar(original,repeticao):
    origem=analise.ler(original/'campanha.json');nova=analise.ler(repeticao/'campanha.json')
    if not nova.get('fim_utc') or nova.get('erro') or nova.get('falhas_restauracao'):
        raise ValueError('Repeticao incompleta ou restauracao com falha')
    novas={r['nome'] for r in nova['resultados']}
    selecionados={}
    for nome in CENARIOS:
        pasta=(repeticao if nome in novas else original)/nome
        if pasta.is_symlink():raise ValueError('Pasta de cenario nao pode ser link simbolico')
        m=analise.ler(pasta/'execucao.json')
        if m['status'] not in ['concluido','com_falhas']:raise ValueError('Cenario incompleto: '+nome)
        with (pasta/'serie-segundos.csv').open() as f:r=analise.conferir_relogios(m,list(csv.DictReader(f)))
        if not r['valido']:raise ValueError('Cenario com relogios inconsistentes: '+nome)
        selecionados[nome]={'pasta':pasta,'metadata':m,'relogios':r}
    manuais=[s['metadata'] for n,s in selecionados.items() if n.startswith('manual-')]
    parametros={(m['config']['metodo'],m['config']['base_url'],sum(e['duracao_s'] for e in m['etapas']),
                 tuple(e['concorrencia_por_api'] for e in m['etapas'])) for m in manuais}
    if len(parametros)!=1:raise ValueError('A escala manual exige a mesma carga e duracao')
    return origem,nova,selecionados


def consolidar(original,repeticao,destino):
    origem,nova,selecionados=selecionar(original,repeticao)
    destino.mkdir(parents=True,exist_ok=False)
    origens={};resultados=[]
    for nome,s in selecionados.items():
        p=s['pasta'];graficos.publicar(p,destino/nome,limite_compressao=0)
        for arquivo in EXTRAS:
            src=p/arquivo
            if src.is_file() and not src.is_symlink():shutil.copy2(src,destino/nome/arquivo)
        digest=sha_http(p)
        if sha_http(destino/nome)!=digest:raise ValueError('CSV publicado divergiu da origem: '+nome)
        origens[nome]={'campanha':p.parent.name,'run_id':s['metadata']['run_id'],
                       'inicio_utc':s['metadata']['inicio_carga_utc'],'sha256_http_descompactado':digest,
                       'relogios':s['relogios']}
        resultados.append({'nome':nome,'status':s['metadata']['status'],'cronologia_valida':True})
    # Cada execucao preserva o proprio comando completo. Comandos de orquestracao ficam separados.
    for raiz,sufixo in [(original,'original'),(repeticao,'repeticao')]:
        for arquivo in ['campanha.json','ambiente.json','comandos.jsonl','estado-final.json']:
            if (raiz/arquivo).exists():shutil.copy2(raiz/arquivo,destino/(sufixo+'-'+arquivo))
    for arquivo in ['ambiente.json','estado-final.json','hpa-config.json']:
        shutil.copy2(repeticao/arquivo,destino/arquivo)
    shutil.copy2(original/'dataset-cache.json',destino/'dataset-cache.json')
    salvar={'inicio_utc':origem['inicio_utc'],'fim_utc':nova['fim_utc'],'contexto':nova['contexto'],
            'config':origem['config'],'resultados':resultados,'falhas_restauracao':[],
            'consolidado_em_utc':datetime.now(timezone.utc).isoformat(),
            'nota':'Execucoes selecionadas de 13 e 14/11/2026; repeticoes substituem somente os cenarios com relogio invalido. Mesmo cluster, limites, carga e duracao. Banco de ingestao cresce entre execucoes; variacao de data/host nao foi isolada.'}
    (destino/'campanha.json').write_text(json.dumps(salvar,ensure_ascii=False,indent=2))
    (destino/'origens.json').write_text(json.dumps(origens,ensure_ascii=False,indent=2))
    analise.analisar(destino)
    with (destino/'README.md').open('a') as f:
        f.write('\n## Origem e auditoria da seleção\n\n'+salvar['nota']+'\n\n')
        f.write('Os pilotos e as execuções com relógio inconsistente não integram este conjunto. Cada CSV HTTP foi conferido por SHA-256 após eventual descompactação. [Manifesto de origens e relógios](origens.json).\n\n')
        f.write('| Cenário | Campanha de origem | Início UTC |\n| --- | --- | --- |\n')
        for nome,o in origens.items():f.write('| '+nome+' | '+o['campanha']+' | '+o['inicio_utc']+' |\n')
    print('Consolidado:',destino)
    return destino

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--original',type=Path)
    p.add_argument('--repeticao',type=Path);p.add_argument('--saida',type=Path,required=True)
    p.add_argument('--campanhas',type=Path,nargs='+',help='Campanhas APP-08 com repeticoes/tentativas explicitas.')
    p.add_argument('--p95-aceitavel-ms',type=float,default=50)
    p.add_argument('--sem-figuras',action='store_true')
    a=p.parse_args()
    if a.campanhas:
        if a.original or a.repeticao:p.error('Escolha --campanhas ou o modo historico --original/--repeticao.')
        from analise_campanha import publicar
        publicar(a.campanhas,a.saida,a.p95_aceitavel_ms,not a.sem_figuras)
    else:
        if not a.original or not a.repeticao:p.error('Informe --campanhas ou --original e --repeticao.')
        if analise.ler(a.original/'campanha.json').get('versao',0)>=4:
            from analise_campanha import publicar
            publicar([a.original,a.repeticao],a.saida,a.p95_aceitavel_ms,not a.sem_figuras)
        else:consolidar(a.original,a.repeticao,a.saida)
