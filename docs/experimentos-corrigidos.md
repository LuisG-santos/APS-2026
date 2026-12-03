# Campanha da aplicação corrigida — APP-08

O gerador continua em Python, com biblioteca padrão para HTTP, concorrência e CSV. NumPy/Matplotlib continuam sendo usados na análise. Os `req.py` das APIs permanecem simuladores simples.

A APP-08 implementa a coleta e a [APP-09 adapta a análise](analise-campanha.md) ao formato de repetições. **A APP-10 está em execução:** laboratório novo preparado, validação funcional no Ingress e piloto separado aprovados em 02/12/2026. A campanha final precisa terminar e ser auditada antes de ser apresentada como resultado. Evidências de novembro continuam históricas.

## Laboratório separado

O preparador agora usa o cluster **aps-corrigida**, contexto `kind-aps-corrigida`, kubeconfig `.local/experimentos-corrigidos/kubeconfig` e gateway `http://localhost:30082`. Não reutiliza o Docker Desktop principal nem `aps-etapa5`, não altera o contexto global e não remove seus volumes.

`infra/experimentos/kind.yaml` mantém um control-plane de apoio e dois workers para as APIs. PostgreSQL e RabbitMQ ficam no apoio; a drenagem só pode atingir os workers validados. Os três nós kind são containers compartilhando host/engine; suas capacidades não representam três máquinas físicas independentes.

O preparador constrói/carrega as imagens atuais, gera credenciais exclusivas **somente para esse laboratório**, provisiona quatro schemas/usuários e aplica migrations antes de iniciar as APIs. Oito Secrets do laboratório separam administração, provisionamento, migrations, runtime e fila. Uma preparação parcial interrompe o processo em vez de regenerar senhas. A aplicação do diretório inteiro de Secrets reais não faz parte do fluxo.

As duas imagens `aps-alagamento:experimentos-v0` e `experimentos-v1` derivam de `app06-v1` e diferem no marcador de versão. O manifesto não sobrescreve esse marcador com um valor fixo de `APP_VERSION`.

## Instalação e comandos

Requer Python 3.9+, ambiente virtual com `scripts/desempenho/requirements.txt`, Docker, kubectl e kind. Não executar no meio de outra campanha disputando os mesmos recursos.

```sh
source .venv-desempenho/bin/activate
python scripts/desempenho/preparar_etapa5.py
python scripts/desempenho/experimentos.py
```

O preparador foi executado na APP-10 contra o novo cluster `aps-corrigida`, com provisionamento e migrations concluídos. O laboratório consome recursos adicionais do mesmo engine; não há isolamento físico em relação aos ambientes preservados. Os arquivos `infra/etapa5/` e resultados históricos são preservados. Não executar o preparador novamente sobre uma campanha em andamento.

A campanha padrão faz três repetições completas. Cada repetição inclui:

| Condição | Configuração padrão |
|---|---|
| Linha de base | Uma réplica de alagamento, HPA desse domínio ausente; degraus 1/2/4/8/16/32/64, 25 s cada, 5 s de aquecimento por degrau |
| Escala manual | 1/2/4/8 réplicas; 8 trabalhadores, 60 s por tamanho |
| HPA | 2–10 réplicas; rampa de 1 até 8 trabalhadores em 120 s, patamar 120 s, recuperação 180 s sem novos envios |
| Falhas | Exclusão de pod e drenagem de worker em execuções separadas; duas réplicas, dois trabalhadores, 150 s cada; ação após 20 s |
| Atualização | Rolling update, undo e comparação adicional sem preStop; duas réplicas e dois trabalhadores, 120 s por execução |
| Cache | GET de sensores com/sem Redis; uma réplica, oito trabalhadores, 60 s por modo; cadastro constante conferido por hash |

A campanha de referência mede alagamento. O coletor `carga.py` continua permitindo uma API ou as três simultaneamente. Concorrência significa trabalhadores em laço fechado: cada um espera o corpo da resposta antes do próximo envio. Não significa uma taxa fixa de requisições por segundo.

As três repetições completas podem ultrapassar 90 minutos, incluindo recuperação e rollouts. Para executar somente uma condição, com parâmetros explícitos:

```sh
python scripts/desempenho/experimentos.py --somente manual --repeticoes 3 --duracao 60 --concorrencia 8
python scripts/desempenho/experimentos.py --somente hpa --repeticoes 3 --rampa-segundos 120 --patamar 120 --recuperacao 180
```

Apenas subconjuntos não completam a campanha de seis experimentos. Não comparar a base histórica de outro cluster com a escala manual deste laboratório.

## Recuperação e validade

Antes de cada condição, o runner exige prontidão pelo gateway, réplicas prontas iguais às desejadas e CPU por container de API/gateway/banco abaixo do limite declarado durante um intervalo contínuo. Padrões: 20 s de estabilidade, prazo de 180 s e CPU máxima de 100m. São critérios do protocolo, não um limite de capacidade da aplicação.

A recuperação não exige HPA ausente no episódio de HPA. Somente a linha de base verifica uma réplica e ausência de HPA, no domínio selecionado. Ausência de métricas impede declarar recuperação; não é interpretada como CPU zero.

Timeout, HTTP 5xx e falha de conexão são resultados de desempenho e permanecem nos CSVs. **Não há retry automático de POST.** Um erro do gateway sem X-Versao não é tratado como prova de versão antiga. Versão explicitamente incompatível, sucesso sem identificação esperada, desvio de relógio superior a um segundo, coleta incompleta e interrupção invalidam a medição correspondente.

Ctrl+C preserva os arquivos e tenta restaurar template, réplicas, HPA e agendamento do nó. `falhas_restauracao` precisa estar vazio; restauração incompleta não aparece como campanha concluída. O runner não faz limpeza automática de leituras, filas ou volumes.

## Repetição e substituição

Uma repetição estatística executa novamente o mesmo protocolo. Cada uma tem `repeticao-01-tentativa-01/`, `repeticao-02-tentativa-01/` etc., com seu `repeticao.json`, condições e brutos.

Uma medição inválida não é apagada nem substituída automaticamente. Para refazer uma repetição, informar seu registro inválido, o mesmo protocolo, uma única repetição e a justificativa:

```sh
python scripts/desempenho/experimentos.py --repeticoes 1 \
  --substitui evidencias/desempenho/CAMPANHA/repeticao-02-tentativa-01/repeticao.json \
  --motivo-substituicao "Computador suspendeu durante a medição"
```

Se o protocolo original usou `--somente` ou parâmetros diferentes dos padrões, repetir esses mesmos parâmetros, inclusive `--aquecimento-comparacao`. O script recusa substituir uma repetição válida por preferência de resultado. A nova campanha registra repetição 2/tentativa 2 e a referência anterior; isso não aumenta a amostra estatística para quatro repetições. Os dois brutos permanecem disponíveis. Imagens/ambiente registrados também precisam ser conferidos ao consolidar, sem misturar revisões da aplicação.

## Dados e metadados preservados

- `campanha.json`: protocolo, condições, repetições/tentativas, validade e restauração.
- `ambiente.json`: snapshots públicos dos workloads, recursos, réplicas, versões e capacidade dos nós.
- `execucao.json` de cada condição: comando, seed, cadastro, hash do conjunto de sensores, rotas e modelo de carga; commit e hashes dos scripts; hardware do gerador e recursos do engine quando disponíveis.
- `http.csv`: cada requisição, tempo monotônico, horário UTC, status, falha, pod/versão e leitura.
- `kubernetes.csv`/`recursos.csv`: réplicas, HPA, imagens, requests/limits e CPU/memória. Lacunas ficam explícitas.
- `eventos.jsonl`/`observacoes.jsonl`: ações, pods/UIDs/nós, image IDs, HPA e instantes de prontidão.
- `recuperacao.csv`: verificações anteriores à condição, fora das amostras HTTP de desempenho.

A seed reproduz a sequência de valores por trabalhador, não IDs, timestamps ou agendamento de threads. Leituras acumulam no banco; o cadastro usado na comparação de cache é reutilizado e conferido antes/depois. CPU/modelo de host e capacidade Docker podem ficar ausentes quando a consulta falha; registrar a lacuna, sem inventar recursos.

O formato novo separa diretórios por repetição/tentativa. A [análise atual](analise-campanha.md) aceita esse arranjo e as campanhas substitutas, gerando tabelas, PDF e painéis individuais em um destino novo. `graficos.py` continua servindo para inspecionar uma condição isolada.

## Testes sem cluster

```sh
npm run test:app08
npm run test:desempenho
```

Os testes usam HTTP local e snapshots/ações Kubernetes simulados. Conferem rampa, tipos, versão, falhas/timeouts, interrupção, suspensão, recuperação, repetições e substituição. Não constituem evidência de capacidade, HPA real, drenagem ou tolerância a falhas do cluster.

## Execução final registrada — APP-10

Após piloto de uma réplica (não incluído na amostra final), foram escolhidos degraus 1/2/4/8/16: o piloto já ultrapassou P95 de 50 ms em 4 trabalhadores. A campanha final mantém os demais padrões da tabela, com três repetições. O patamar de 50 ms é um critério de demonstração, não um SLA externo.

```sh
PATH="$PWD/.local/ferramentas:$PATH" .venv-desempenho/bin/python \
  scripts/desempenho/experimentos.py --repeticoes 3 \
  --degraus-base 1,2,4,8,16 \
  --saida evidencias/desempenho/app10-campanha-final-20261202
```

O caminho de saída é exclusivo desta execução. Não rodar o comando em paralelo com a campanha atual; uma repetição futura precisa de novo destino. Até a coleta terminar, `campanha.json` e os CSVs são parciais.

**Atualização da primeira tentativa:** essa campanha foi invalidada na primeira repetição por lacuna de coleta do HPA, com brutos preservados. Foram observados reinícios do RabbitMQ por liveness; suas probes passaram a usar verificação leve de processo e prontidão TCP, conforme a orientação de [monitoramento do RabbitMQ](https://www.rabbitmq.com/docs/monitoring). O snapshot do ambiente agora registra as probes, e falhas do kubectl distinguem categoria/código sem exportar stderr. Um novo piloto de HPA precisa validar a alteração antes da nova série final. Não combinar a campanha invalidada com a nova configuração para completar três repetições.

Os novos pilotos de HPA/base com probes corrigidas foram válidos (HPA com um HTTP 502 preservado, zero lacunas e broker sem reinícios). A série vigente, iniciada depois desse diagnóstico, usa novo destino:

```sh
PATH="$PWD/.local/ferramentas:$PATH" .venv-desempenho/bin/python \
  scripts/desempenho/experimentos.py --repeticoes 3 \
  --degraus-base 1,2,4,8,16 \
  --saida evidencias/desempenho/app10-campanha-final-v2-20261202
```

**Tentativa v2 invalidada antes da carga por descontinuidade de relógio.** O comando é registro dessa tentativa; uma nova execução exige destino novo e janela sem suspensão. Os dois conjuntos anteriores permanecem inválidos e separados. Os pilotos não aumentam o número de repetições da série final. Não executar campanhas em paralelo.

A execução completa foi adiada por decisão do usuário. Não há campanha de carga ativa. Na retomada, conferir o laboratório e escolher destino novo; preservar clusters, volumes e evidências anteriores.
