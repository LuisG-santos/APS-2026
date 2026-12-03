"""Repete a base com recuperação entre execuções e reúne os CSVs sem perder os originais."""
import copy
import csv
import json
import shlex
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from graficos import ler_resultados, salvar_resumo


def executar_repeticoes(args, interromper, executar_uma, recuperar):
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    pasta = Path(args.saida) if args.saida else Path('evidencias/desempenho') / run_id
    pasta.mkdir(parents=True, exist_ok=False)
    metadata = {'versao': 3, 'run_id': run_id, 'status': 'preparando', 'observado_s': 0,
                'etapas': [], 'sensores': {}, 'execucoes': [], 'recuperacoes': [],
                'config': {'apis': [], 'perfil': 'base', 'metodo': args.metodo},
                'comando': shlex.join([sys.executable, 'scripts/desempenho/carga.py'] + args.argumentos)}
    (pasta/'execucao.json').write_text(json.dumps(metadata, indent=2))
    inicio = None
    codigo = 0
    writers, arquivos = {}, []
    campos_recuperacao = ['hora_utc','repeticao_seguinte','saudavel','estavel_s','cpu_max_m','erro']
    with (pasta/'recuperacao.csv').open('w', newline='', encoding='utf-8') as f:
        registro = csv.DictWriter(f, fieldnames=campos_recuperacao);registro.writeheader()
        def registrar(linha):
            registro.writerow(linha);f.flush()
        try:
            for numero in range(1, args.repeticoes+1):
                if interromper.is_set():
                    codigo = 130
                    break
                print('Aguardando estabilidade antes da repetição', numero, flush=True)
                recuperacao = recuperar(numero, registrar)
                metadata['recuperacoes'].append(recuperacao)
                child = copy.copy(args)
                child.repeticoes = 1
                child.saida = str(pasta / ('repeticao-' + str(numero)))
                child.argumentos = args.argumentos + ['--repeticoes','1','--saida',child.saida]
                rc, subpasta = executar_uma(child)
                m = json.loads((subpasta/'execucao.json').read_text())
                metadata['execucoes'].append({'pasta':subpasta.name,'status':m['status'],'codigo':rc})
                if 'inicio_monotonico_s' not in m:
                    metadata.update(status=m['status'],config=m['config'],etapas=m['etapas'],sensores=m.get('sensores',{}))
                    for nome in ('http.csv','kubernetes.csv','recursos.csv'):
                        shutil.copy2(subpasta/nome,pasta/nome)
                    codigo=rc or 1
                    break
                if inicio is None:
                    inicio = m['inicio_monotonico_s']
                    metadata.update(inicio_carga_utc=m['inicio_carga_utc'], ambiente=m.get('ambiente',{}),
                                    kubernetes_inicial=m.get('kubernetes_inicial'), base_cluster_inicial=m.get('base_cluster_inicial'))
                    metadata['proveniencia']=m.get('proveniencia',{})
                    metadata['dataset']=m.get('dataset',{})
                    metadata['config'] = {**m['config'], 'repeticoes': args.repeticoes,
                                          'estabilidade_s': args.estabilidade, 'recuperacao_timeout_s': args.recuperacao_timeout,
                                          'cpu_recuperacao_max_m': args.cpu_recuperacao_max_m}
                offset = m['inicio_monotonico_s']-inicio
                if metadata['etapas']:
                    fim_anterior = sum(e['duracao_s'] for e in metadata['etapas'])
                    metadata['etapas'].append({'nome':'recuperacao-r'+str(numero-1),
                        'duracao_s':max(0,offset-fim_anterior),'concorrencia_por_api':0})
                for e in m['etapas']:
                    metadata['etapas'].append({**e,'nome':e['nome'].replace('r1-','r'+str(numero)+'-',1),'repeticao':numero})
                for api, sensores in m.get('sensores',{}).items():
                    metadata['sensores'].setdefault(api,[]).extend(sensores)
                for nome in ('http.csv','kubernetes.csv','recursos.csv'):
                    with (subpasta/nome).open(newline='',encoding='utf-8') as origem:
                        reader = csv.DictReader(origem)
                        if nome not in writers:
                            destino = (pasta/nome).open('w',newline='',encoding='utf-8')
                            arquivos.append(destino)
                            writers[nome]=csv.DictWriter(destino,fieldnames=reader.fieldnames)
                            writers[nome].writeheader()
                        for linha in reader:
                            for campo in ('inicio_s','fim_s') if nome=='http.csv' else ('tempo_s',):
                                linha[campo]=float(linha[campo])+offset
                            if nome=='http.csv':
                                linha['etapa']=linha['etapa'].replace('r1-','r'+str(numero)+'-',1)
                                linha['repeticao']=numero
                            writers[nome].writerow(linha)
                for arquivo in arquivos: arquivo.flush()
                metadata['observado_s']=offset+m['observado_s']
                metadata['fim_http_s']=offset+m['fim_http_s']
                metadata['status']='executando'
                (pasta/'execucao.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2))
                if m['status'] not in ('concluido','com_falhas','interrompido'):
                    metadata['status']=m['status'];codigo=rc or 1
                    break
                if rc == 130:
                    codigo = 130
                    break
                codigo = max(codigo,rc)
            if metadata['status'] == 'executando':
                metadata['status']='interrompido' if codigo==130 else 'com_falhas' if codigo else 'concluido'
        except InterruptedError:
            codigo=130;metadata['status']='interrompido'
        except (RuntimeError,OSError,ValueError) as e:
            codigo=1;metadata['status']='recuperacao_incompleta';metadata['erro_execucao']=str(e)
            print('Falha:',e,file=sys.stderr)
        finally:
            for arquivo in arquivos: arquivo.close()
            metadata['fim_utc']=datetime.now(timezone.utc).isoformat()
            (pasta/'execucao.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2))
    if (pasta/'http.csv').exists():
        m,h,k=ler_resultados(pasta);salvar_resumo(pasta,m,h,k)
    print('Base consolidada:',pasta,metadata['status'],flush=True)
    return codigo,pasta
