"""Metadados públicos e validade da medição; não lê arquivos de credenciais."""
import hashlib
import json
import os
import platform
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]


def consultar(comando):
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def ambiente_host():
    host = {'sistema': platform.system(), 'arquitetura': platform.machine(),
            'python': platform.python_version(), 'cpu_modelo': platform.processor() or None,
            'cpus_logicas': os.cpu_count(), 'memoria_bytes': None}
    if platform.system() == 'Darwin':
        host['cpu_modelo'] = consultar(['sysctl', '-n', 'machdep.cpu.brand_string']) or host['cpu_modelo']
        memoria = consultar(['sysctl', '-n', 'hw.memsize'])
        host['memoria_bytes'] = int(memoria) if memoria and memoria.isdigit() else None
    else:
        try:
            host['memoria_bytes'] = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
        except (ValueError, OSError, AttributeError):
            pass
    docker = consultar(['docker', 'info', '--format', '{"cpus":{{.NCPU}},"memoria_bytes":{{.MemTotal}},"engine":{{json .ServerVersion}}}'])
    try:
        vm = json.loads(docker) if docker else None
    except ValueError:
        vm = None
    arquivos = ['scripts/desempenho/' + n + '.py' for n in ['carga','experimentos','preparar_etapa5','repeticoes','metadados']]
    fontes = {p: hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in arquivos}
    git_estado=consultar(['git','-C',str(ROOT),'status','--porcelain'])
    return {'host_gerador': host, 'docker_engine_recursos': vm,
            'git_commit': consultar(['git', '-C', str(ROOT), 'rev-parse', 'HEAD']),
            'git_alterado': None if git_estado is None else bool(git_estado),
            'sha256_scripts': fontes,
            'versoes': {nome: consultar(cmd) for nome, cmd in {
                'kubectl_cliente': ['kubectl','--kubeconfig',os.devnull,'version','--client','-o','json'],
                'kind': ['kind','version'], 'node_host': ['node','--version']}.items()},
            'nota_capacidade': 'Nós kind compartilham host/engine. Não somar suas capacidades como máquinas físicas independentes. Recursos Docker não comprovam reserva exclusiva para o cluster.',
            'lacunas': [k for k,v in {'cpu_modelo':host['cpu_modelo'],'memoria_host':host['memoria_bytes'],'docker_engine':vm}.items() if v is None]}


def dataset(sensores, seed, metodo, rotas):
    canonico = json.dumps(sensores, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return {'sha256_cadastro': hashlib.sha256(canonico.encode()).hexdigest(),
            'quantidade_sensores': {api:len(lista) for api,lista in sensores.items()},
            'semente_valores':seed, 'metodo':metodo, 'rotas':rotas,
            'modelo':'Laço fechado: cada trabalhador espera a resposta antes de enviar outra requisição; sem retry de POST.',
            'limites':'Seed reproduz valores por trabalhador, não o agendamento, IDs ou timestamps UTC. POSTs permanecem no banco; a quantidade de leituras cresce durante a campanha.'}


def conferir_continuidade(inicio_utc, inicio_monotonico, limite=1):
    desvio = abs((time.time()-inicio_utc)-(time.perf_counter()-inicio_monotonico))
    if desvio > limite:
        raise RuntimeError('Relogios divergiram mais de 1 s; possivel suspensao. Medicao invalidada; bruto preservado.')


def protocolo(args):
    campos = ['somente','duracao','concorrencia','duracao_evento','semente','degraus_base','duracao_base',
              'aquecimento_base','aquecimento_comparacao','rampa_segundos','patamar','recuperacao','estabilidade',
              'recuperacao_timeout','cpu_recuperacao_max_m','base_url']
    return {k:getattr(args,k) for k in campos}


def validar_substituicao(caminho, config):
    original = json.loads(Path(caminho).read_text(encoding='utf-8'))
    if original.get('valida') is not False:
        raise ValueError('Substituição exige repetição anterior explicitamente inválida; não escolher uma medição válida por desempenho.')
    if original.get('protocolo') != config:
        raise ValueError('Substituição exige o mesmo protocolo; mudar condições inicia outra campanha.')
    return original
