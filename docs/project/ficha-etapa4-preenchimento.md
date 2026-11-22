# Preenchimento da ficha APS - Etapa 4

**[Abrir a ficha original preenchida em PDF](../../output/pdf/ficha-etapa4-preenchida.pdf).** O arquivo preserva os anexos originais e inclui uma página com as medições complementares. Identificação, assinaturas e avaliação do professor permanecem em branco.

Este guia usa a medição real de **13/11/2026**, com as APIs na versão `etapa4-v2`. O grupo preencherá identificação, integrantes e assinaturas. Avaliação e visto pertencem ao professor.

## 1. Ambiente e rotas

- Domínio: monitoramento ambiental urbano, com alagamento, qualidade do ar e trânsito.
- Máquina: Apple M5, 10 núcleos lógicos e 16 GiB de RAM; Docker Desktop com 10 vCPUs e aproximadamente 7,75 GiB disponíveis ao engine.
- Cluster: Docker Desktop, um nó, namespace `aps`. Gerador na mesma máquina.
- Ingestão: POST de leituras das três APIs, simultaneamente, pelo Ingress em `http://localhost:30080`.
- Consulta: GET `/qualidade-ar/get/qualidade-ar/media-estacoes`, agregando PM2.5 por estação no PostgreSQL, sem cache.

Os POSTs exercitam validação, escrita e o fluxo normal de tarefas/alertas. O GET exercita leitura e agrupamento no banco. Seu período foi fixado antes da medição, sem novos POSTs durante essa fase. Essa separação permite comparar as duas operações sem uma consulta que cresce a cada requisição.

## 2. Checklist: evidências dos 13 itens

Os itens abaixo têm implementação e evidência local. Para entregar o requisito de arquivos **no repositório**, o grupo ainda precisa revisar, fazer commit e enviar as alterações, incluindo a campanha liberada no `.gitignore`.

| Nº | Evidência para marcar na ficha |
| --- | --- |
| 1 | Gerador autoral em [carga.py](../../scripts/desempenho/carga.py), com coordenação das rodadas em [repeticoes.py](../../scripts/desempenho/repeticoes.py). |
| 2 | `-c`/`--concorrencia` e `-d`/`--duracao`; comandos exatos nos `execucao.json`. |
| 3 | `--perfil base --degraus 1,2,4,8`, crescendo a concorrência em degraus. |
| 4 | `http.csv` ou `http.csv.gz` por requisição; P50/P95/P99 em `resumo.json` e `degraus.csv`. |
| 5 | OK/s, falhas e taxa de erros nesses resumos e nos painéis. |
| 6 | `--timeout 10`; erros HTTP, conexão, timeout e validação separados; sem repetir automaticamente POST. Casos de erro também cobertos pelos testes locais. |
| 7 | CSV bruto, CSV por segundo, JSON de resumo/configuração e originais de cada repetição preservados. |
| 8 | X-Pod/X-Versao no CSV; contagem por pod no resumo da distribuição. |
| 9 | `serie-segundos.csv` com hora UTC, inclusive para associar medições futuras da Etapa 5. |
| 10 | `estado-base.json` e `kubernetes.csv`: uma réplica desejada/atual/pronta por API, sem HPA durante a base. HPAs restaurados depois. |
| 11 | Tabelas por 1/2/4/8 trabalhadores: P95 aumenta e vazão cai. Parada por saturação, permitida pelo anexo; 16/32/64 não medidos nesta campanha. |
| 12 | `recursos.csv` (`kubectl top`) e `cgroups.csv`/`evidencia-cpu.json` (CPU e throttling). Gateway dominante no POST; banco no GET agregado. |
| 13 | PNG por API, PNG de latência/vazão por carga e PDF, na pasta revisada da campanha. |

[Abrir o relatório com todas as tabelas, gráficos e links](../../evidencias/base/etapa4-estavel-20261113T174139Z/README.md).

## 3. Tabela da linha de base

Use **25 s por degrau**, **5 s descartados** e **três repetições**. O relatório apresenta medianas e faixa mínimo–máximo de vazão entre as rodadas. Se o professor pedir uma execução individual, copie a rodada identificada em `degraus.csv`, mantendo seus números juntos.

Para a ficha principal, é possível usar a tabela de alagamento, informando que qualidade do ar e trânsito recebiam carga simultânea. Não apresentar esses números como capacidade isolada do serviço.

| Trabalhadores por API | Requisições (mediana) | OK/s (mediana) | P50 ms | P95 ms | P99 ms | Erros % | CPU API top m |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 8926 | 446,30 | 1,91 | 3,30 | 5,75 | 0 | 118 |
| 2 | 6810 | 340,50 | 2,58 | 23,43 | 57,94 | 0 | 356 |
| 4 | 1177 | 58,85 | 5,09 | 324,37 | 898,13 | 0 | 282 |
| 8 | 244 | 12,20 | 196,24 | 2709,30 | 3433,52 | 0 | 52 |
| 16/32/64 | Não medidos: saturação já identificada | — | — | — | — | — | — |

**Frase de referência:** “Com uma réplica por API e ingestão simultânea nos três domínios, alagamento apresentou sua maior mediana observada de 446,30 respostas válidas/s e P95 de 3,30 ms com um trabalhador. Ao subir para dois e quatro trabalhadores por API, a vazão caiu e o P95 aumentou; em oito chegou a 2709,30 ms. O gateway se aproximou de 500m, com throttling, sendo o gargalo dominante observado.”

No campo “o que saturou primeiro”, registre **outro: gateway**, explicando que a amostragem identifica o gargalo dominante e não determina a ordem exata de todos os componentes. A CPU da API cai nos níveis extremos porque recebe menos trabalho. Não atribua a saturação à API apenas porque ela é a rota medida.

**Consulta agregada:** com um trabalhador, 31,70 OK/s e P95 de 53,02 ms; com oito, 16,80 OK/s e P95 de 705,90 ms. O PostgreSQL permanece próximo de 500m, com throttling: esse é o recurso limitante observado nessa rota e conjunto de dados.

**Sobre erros:** a tabela medida tem 0%. O CSV completo de POST preserva uma falha 502 no aquecimento da terceira rodada de trânsito. Não afirmar que toda a campanha foi isenta de erros.

## 4. Demonstração ao vivo

O cluster foi deixado com duas réplicas por API e HPA ativo. Para demonstrar a distribuição nessa condição, com o ambiente virtual ativado e na raiz do projeto:

```sh
python scripts/desempenho/carga.py --api alagamento -c 8 -d 20 --exigir-pod
```

O comando cria uma pasta nova. Abra `resumo.json` e mostre `por_pod`, `sucessos_por_s`, `p95_ms` e os erros. Na demonstração já registrada foram **891,58 OK/s**, **P95 41,85 ms** e **8.930/8.931 respostas por pod**. Uma nova execução terá seus próprios números.

Para localizar a maior latência da execução registrada, sem dependências adicionais:

```sh
python3 - <<'PY'
import csv
from pathlib import Path
p = Path('evidencias/base/etapa4-estavel-20261113T174139Z/distribuicao/http.csv')
with p.open(newline='', encoding='utf-8') as f:
    maior = max(csv.DictReader(f), key=lambda r: float(r['duracao_ms']))
print({k: maior[k] for k in ('inicio_utc', 'duracao_ms', 'status', 'pod')})
PY
```

Fala para explicar o percentil: “P95 é o tempo até o qual 95% das respostas válidas chegaram. Se o P95 é 42 ms, cerca de 95% ficaram até esse valor e 5% levaram mais. Ele não é o tempo máximo. Também mostramos os erros, porque respostas que falharam não entram na latência de sucesso.”

Se o professor pedir uma nova **linha de base**, siga o procedimento de [desempenho](../desempenho.md#linha-de-base-da-etapa-4): remover HPAs, manter uma réplica e restaurar a configuração ao final. O comando curto acima demonstra distribuição e não substitui a base de uma réplica.

## 5. Construído e dificuldades

Sugestão para a seção 7 da ficha:

> Foi implementado um gerador autoral em Python com concorrência e duração configuráveis, carga em degraus, medição por requisição, identificação do pod, série por segundo e gráficos de percentis/vazão. A linha de base foi repetida três vezes para POST e GET agregado, com recuperação verificada entre rodadas. A sobrecarga revelou limitação no gateway durante a ingestão e CPU do banco na agregação. O experimento compartilha o host entre gerador e cluster; por isso os resultados são uma referência desse ambiente. HPAs e réplicas foram restaurados após os testes.

Os dados técnicos estão preparados. Faltam a revisão/commit/envio pelo grupo e a apresentação ao professor; preencher os campos pessoais e as assinaturas conforme combinado. A Etapa 5 continua sendo outra fase: comparar escala, tolerância a falhas e atualização sob carga com essa referência.
