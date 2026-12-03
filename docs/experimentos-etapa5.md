# Etapa 5 - experimentos de escalabilidade e resiliência

> **Guia histórico de novembro.** Após a APP-08, os scripts de preparação/execução usam outro laboratório e formato de repetições. Para executar a aplicação corrigida, siga [campanha corrigida](experimentos-corrigidos.md). Os resultados e exemplos abaixo descrevem a arquitetura/condições anteriores; não os apresentar como validação da revisão atual.
Esta etapa mede o comportamento sob mudanças no cluster. Cada experimento tem hipótese, procedimento, arquivos brutos, tabela, gráfico e análise. O gerador continua sendo o Python autoral da Etapa 4; não usamos Postman/Locust para substituir a medição.

## Laboratório separado

O Kubernetes atual do Docker Desktop permanece na porta 30080. Os experimentos usam **outro cluster**, `aps-etapa5`, criado com kind: um control-plane e dois workers, acessível por `http://localhost:30081`. Os nós são containers, compartilham a VM do Docker e o host; não são três máquinas físicas independentes.

O control-plane recebe PostgreSQL, fila, worker, cache, gateway e metrics-server. As três APIs são agendadas nos dois workers, com distribuição preferencial por hostname. Assim é possível drenar um worker sem remover o banco de volume local. O banco e a fila têm dados próprios do laboratório; não são cópias nem usam credenciais dos arquivos `.env` do projeto.

Essa topologia **não torna o banco ou o control-plane altamente disponíveis**. Os volumes locais permanecem vinculados ao nó de apoio. O experimento testa manutenção de um worker, não a perda completa do host ou do banco.

## Preparar

Pré-requisitos: Docker em execução, kubectl, kind v0.33.0 e as imagens locais indicadas no script. A configuração dos nós fixa Kubernetes v1.36.4 por digest. O [guia oficial do kind](https://kind.sigs.k8s.io/docs/user/quick-start/) explica instalação e carregamento de imagens.

Na raiz do projeto:

```sh
python3 scripts/desempenho/preparar_etapa5.py
```

Se o binário estiver fora do PATH, informe `--kind /caminho/para/kind`. O preparador reaproveita os manifestos públicos por uma lista explícita, aplica adaptações somente no cluster novo e cria credenciais aleatórias para ele. Não lê `.env`, `.env.k8s` ou manifestos `*.local.yaml`. O kubeconfig do laboratório fica em `.local/etapa5/kubeconfig`, ignorado no Git. O contexto global não é alterado.

As imagens `aps-alagamento:etapa5-v0` e `etapa5-v1` derivam da mesma API `etapa4-v2`, alterando a identificação da versão na imagem. Esse é um ensaio de implantação e coexistência com contrato HTTP preservado; não há uma funcionalidade nova na v1. O manifesto do laboratório retira o override de APP_VERSION para que X-Versao acompanhe a imagem.

## Executar os cinco experimentos

Com o ambiente virtual de desempenho ativado:

```sh
python scripts/desempenho/experimentos.py
```

O script aceita somente o contexto isolado e o Ingress local na porta 30081. Confere o rótulo do namespace e dois workers prontos/agendáveis. Não executa ações destrutivas no contexto `docker-desktop`.

A execução completa leva aproximadamente 35 a 40 minutos, incluindo preparação e recuperação. Ela cria `evidencias/desempenho/etapa5-<data>/`. Mantém leituras no banco e espera 15 s de prontidão/CPU baixa antes dos cenários. `Ctrl+C` interrompe novos envios, preserva CSVs e tenta restaurar template, réplicas, HPA e agendamento do nó. Confira `falhas_restauracao` em `campanha.json`; não suponha restauração se houver falhas registradas.

No macOS, o runner usa `caffeinate -i` apenas durante seu processo para evitar suspensão automática, sem mudar preferências permanentes de energia. O analisador rejeita cenários com diferença maior que 1 s entre UTC e monotônico ou com saltos nas âncoras HTTP. Preserve a execução rejeitada e repita os cenários afetados; não publique esses dados como cronologia válida. Para um ensaio menor de troca/undo, `--duracao-evento 90` mantém a ação em 20 s e observa o restante; a configuração padrão é 120 s.

Para executar apenas uma parte:

```sh
python scripts/desempenho/experimentos.py --somente manual
python scripts/desempenho/experimentos.py --somente hpa
python scripts/desempenho/experimentos.py --somente resiliencia
python scripts/desempenho/experimentos.py --somente rolling
python scripts/desempenho/experimentos.py --somente cache
```

### 1. Escala manual

Hipótese: mais réplicas dividem o processamento da API, mas o banco, gateway e host compartilhados podem impedir um ganho linear.

O HPA de alagamento é removido. São feitas quatro execuções de POST na mesma rota, com 1, 2, 4 e 8 réplicas; oito trabalhadores e 60 s em cada uma. Os cinco primeiros segundos são excluídos da tabela, mas mantidos no bruto. `--concorrencia` e `--duracao` ajustam essas condições; não alteram a carga entre os quatro tamanhos.

A referência é **manual-1 deste laboratório**. O ganho é `OK/s(N) / OK/s(1)`, comparado com o ideal N. A fração serial estimada é `s = (1/G - 1/N) / (1 - 1/N)`. Se o ajuste ficar fora de 0 a 1, o relatório não o força a um valor físico: regressão, variação e disputa podem contrariar o modelo de Amdahl. Cada tamanho tem uma execução; a ficha não exige três repetições nesta etapa, mas não se deve afirmar significância estatística.

### 2. HPA com rampa

Hipótese: o uso de CPU aciona o HPA e existe um atraso entre decisão e novas réplicas prontas. A latência pode continuar alta se outro componente limitar o sistema.

Parte de duas réplicas, com mínimo 2/máximo 10, alvo de 60% do request de CPU. Preserva as políticas do projeto: até um pod adicional por 30 s e janela de 120 s para reduzir. A rampa sobe de um até oito trabalhadores em 120 s, mantém 120 s e fica 180 s sem novos envios.

O gerador também aceita esse perfil diretamente, depois de configurar o KUBECONFIG do laboratório na sessão:

```sh
export KUBECONFIG="$PWD/.local/etapa5/kubeconfig"
python scripts/desempenho/carga.py --contexto kind-aps-etapa5 --base-url http://localhost:30081 --api alagamento --perfil rampa --rampa-inicio 1 --rampa-fim 8 --rampa-segundos 120 --patamar 120 --recuperacao 180
```

O relatório associa início, primeiro evento SuccessfulRescale, novos pods prontos, latência e começo da redução. Os eventos Kubernetes têm hora do relógio; as durações do coletor usam monotônico. Não confundir réplica desejada com pronta nem afirmar retorno ao mínimo se os 180 s forem insuficientes.

### 3. Resiliência

Hipótese: o Deployment substitui um pod excluído e outro worker recebe os pods de um nó em manutenção.

Dois pods e dois trabalhadores enviam POST por 150 s. Após 20 s, o runner exclui um pod com encerramento normal. Em outra execução, drena um worker com `kubectl drain --ignore-daemonsets`, respeitando o PodDisruptionBudget de alagamento (`minAvailable: 1`). O control-plane e os volumes ficam fora da drenagem. O script aguarda o substituto pronto no outro worker e executa `uncordon`.

São registrados UID, nome, nó, versões, falhas HTTP e intervalos até prontidão/estabilidade. Exclusão graciosa e drenagem não são uma queda abrupta de máquina; zero falhas é um resultado possível e deve ser mantido se observado.

### 4. Rolling update e undo

Hipótese: `maxUnavailable: 0`, `maxSurge: 1`, readiness e encerramento gracioso permitem trocar a imagem mantendo atendimento.

Com dois pods e dois trabalhadores por 120 s, a imagem muda de v0 para v1 após 20 s. Outra execução faz `kubectl rollout undo` sob a mesma carga. O CSV registra X-Versao e X-Pod; sobreposição dos intervalos de respostas demonstra coexistência. `rollout-history.txt` preserva o histórico.

O ensaio adicional `rolling-sem-prestop` repete a troca removendo apenas o hook antes da janela medida. Ele compara com o hook de cinco segundos do manifesto. A API continua tratando SIGTERM com `server.close`; portanto retirar preStop não equivale a remover todo o encerramento gracioso. Se ambos não tiverem erros, não inventar uma diferença nem concluir que o hook é inútil.

### 5. Cache com e sem

Hipótese: cache reduz consultas ao banco e pode melhorar vazão/latência, conforme o gargalo.

Uma réplica atende GET `/alagamento/get/sensores`, com a mesma concorrência, duração e cadastro nos dois modos. `--reutilizar-sensores` valida o arquivo de preparação e evita novos cadastros entre cenários. Um checksum confirma que a lista não mudou. Sem cache, um override vazio de REDIS_URL seleciona `semCache`; com cache, o override é removido e volta a configuração original Redis, com TTL de 15 s. Não desliga o Redis para fingir ausência de cache nem mistura timeouts de conexão com o custo da consulta.

O teste começa após warm-up de consulta, mas expirações do TTL continuam durante a carga. O dado pode ficar desatualizado por até o TTL, porém não há alteração do cadastro nesta comparação. As leituras POST usam seus próprios sensores e não aumentam a lista.

## Análise, gráficos e publicação

```sh
python scripts/desempenho/analisar_etapa5.py evidencias/desempenho/etapa5-ID --publicar evidencias/etapa5/etapa5-ID
```

O analisador gera tabelas e PNGs para os cinco experimentos, além do README e `resumo-experimentos.json`. O exportador copia somente arquivos conhecidos e comprime CSV HTTP grande sem perder linhas. Recusa destino existente; regenerar gráficos localmente não reenvia carga.

O patamar aceitável, declarado antes da medição, é P95 de 50 ms, em duas janelas consecutivas de 5 s, com pelo menos 20 sucessos/janela e nenhum erro. `--p95-aceitavel-ms` permite outra análise, que precisa declarar o novo critério. Não é um SLO oficial do sistema. Se não houve degradação, o tempo representa confirmação de estabilidade; se não houve amostras suficientes, o resultado fica ausente, não zero. Tempos de prontidão observados por polling são limites superiores com resolução aproximada de dois segundos.

No Python 3.9 do macOS, os processos podem ter origens diferentes para `perf_counter`. O orquestrador calibra sua origem uma única vez pela hora UTC inicial do coletor; a partir daí, ações e esperas usam o relógio monotônico local. O CSV HTTP mantém sua própria origem. Os eventos registram a calibração para alinhar as séries; não se subtraem diretamente contadores de processos diferentes. Horários publicados são UTC (Brasília: UTC-3).

Cada cenário preserva `http.csv[.gz]`, série por segundo, resumo, configuração/comando, recursos e Kubernetes. `observacoes.jsonl` guarda estado sanitizado dos pods/HPA; `eventos.jsonl` marca as ações com UTC e monotônico. Não exporta kubeconfig, credenciais ou Secrets. Os resultados selecionados em `evidencias/etapa5/` devem ser revisados e versionados pelo grupo.

## Checklist da ficha

| Item | Implementação/evidência |
| --- | --- |
| 1 e 2 | manual-1/2/4/8, tabela, ganho/ideal e escala-manual.png. |
| 3 e 4 | Perfil rampa, eventos HPA e linha do tempo com latência/prontidão. |
| 5 e 6 | pod-apagado/node-drenado, UID e worker do substituto, erros e recuperação. |
| 7 e 8 | rolling-update/rollout-undo, X-Versao no bruto, gráfico e histórico. |
| 9 | sem-cache/com-cache, checksum do cadastro e comparacao-cache.png. |
| 10 | README da campanha com hipótese, procedimento, links, tabela/gráfico e análise crítica. |
| 11 | Exportação dos brutos selecionados; fazer commit/envio junto da revisão do grupo. |

## Encerrar o laboratório depois da apresentação

O cluster fica disponível para repetir a demonstração. Quando não precisar mais dele:

```sh
kind delete cluster --name aps-etapa5 --kubeconfig .local/etapa5/kubeconfig
```

Isso remove os nós e os dados do laboratório. As evidências exportadas no projeto permanecem; o cluster `docker-desktop` é independente.

## Fontes dos conceitos

[HPA](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/), [drenagem segura](https://kubernetes.io/docs/tasks/administer-cluster/safely-drain-node/), [Deployment/rolling update](https://kubernetes.io/docs/concepts/workloads/controllers/deployment/) e [terminação e endpoints](https://kubernetes.io/docs/tutorials/services/pods-and-endpoint-termination-flow/).


## Entrega validada de 13 e 14/11/2026

[Relatório e evidências selecionadas](../evidencias/etapa5/etapa5-validada-20261114T172648Z/README.md) · [Ficha preenchida](../output/pdf/ficha-etapa5-preenchida.pdf) · [Resumo e pendência de versionamento](project/status-etapa5.md).

Para reunir uma campanha e repetições somente dos cenários rejeitados, sem misturar cargas diferentes:

```sh
python scripts/desempenho/consolidar_etapa5.py --original evidencias/desempenho/etapa5-ORIGINAL --repeticao evidencias/desempenho/etapa5-REPETICAO --saida evidencias/etapa5/etapa5-SELECIONADA
```

O consolidador exige cenários concluídos, restauração sem falhas na repetição e relógios consistentes; verifica os parâmetros da escala manual. Mantém os comandos e manifestos de origem, confere o SHA-256 dos CSVs HTTP descompactados e publica os brutos em gzip. As fontes locais permanecem intactas. O relatório declara que houve medições em datas diferentes e crescimento do banco; isso limita a interpretação de ganho e da fração serial estimada.
