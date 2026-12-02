# APS 2026 — Monitoramento Urbano

> **APP-03 (02/12/2026):** dados separados em quatro schemas/usuários; publicação local nas APIs e consulta HTTP de alertas. Antes de subir esta versão sobre banco existente, siga [isolamento e migração](docs/isolamento-dados.md). O cluster e os dados atuais não são migrados automaticamente. Campanhas de novembro são históricas.

Projeto acadêmico de Sistemas Distribuídos para receber medições de sensores urbanos, armazenar leituras e gerar alertas assíncronos. O foco da etapa atual é executar a aplicação em **Kubernetes**, demonstrando comunicação, balanceamento, recuperação, persistência e escalonamento.

São **três APIs independentes**, com **dez tipos de sensor**, conectadas ao mesmo **PostgreSQL**, com schemas/usuários isolados, pelo **Prisma ORM**. Redis fornece cache compartilhado; RabbitMQ e um worker separado processam alertas.

## Documentação para o grupo

| Guia | Conteúdo |
|---|---|
| [API e sensores](docs/sensores.md) | Funcionamento, camadas, sensores, banco, rotas, cache e alertas. |
| [Docker e Compose](docs/docker-compose.md) | Dockerfiles, preparação do banco, execução, persistência e teste isolado com APIs reais. |
| [Configuração e infraestrutura](docs/infraestrutura-configuracao.md) | Segredos, separação de acessos, tags e auditoria dos manifestos sem acessar o cluster. |
| [Kubernetes](docs/kubernetes.md) | Componentes, configurações, implantação e roteiro de apresentação. |
| [Análise da campanha](docs/analise-campanha.md) | Repetições/tentativas, mediana/faixa, percentis agrupados, ganho e exportação rastreável. |
| [Campanha corrigida](docs/experimentos-corrigidos.md) | Laboratório isolado, seis condições, repetições/tentativas, recuperação e metadados da versão atual. |
| [Desempenho](docs/desempenho.md) | Carga POST/GET, linha de base por degraus, P50/P95/P99, distribuição por pod, recursos e gráficos. |
| [OpenAPI e eventos](docs/openapi/README.md) | Contratos das três APIs e HTTP interno do worker, exemplos, Swagger local e importação no Postman. |
| [Cliente web](docs/cliente-web.md) | Consulta dos três domínios pelo gateway, imagem, manifestos e laboratório isolado de navegador. |

Roteiros técnicos: [Kubernetes](docs/kubernetes.md), [sensores](docs/sensores.md), [cache](docs/cache.md) e [fila e alertas](docs/alertas.md).

## O que está implementado

- Cadastro de sensores com nome único, tipo e ID; qualidade do ar também registra a estação.
- Recebimento de uma medida por leitura, com validação do JSON, do sensor e do timestamp.
- Consulta de sensores, leituras com sensor associado e alertas de cada domínio.
- Arquitetura controller → service → repository, com contratos TypeScript e validação em execução.
- Cliente web responsivo para consultar sensores, leituras e alertas pelo gateway, com estados de carregamento, vazio e erro.
- Cache Redis de sensores, compartilhado entre réplicas, com expiração e invalidação.
- Leitura e trabalho de alerta gravados na mesma transação; processamento posterior por RabbitMQ e worker.
- Confirmações de envio e processamento, novas tentativas e proteção contra alertas duplicados.
- Dockerfiles em múltiplos estágios e Compose para desenvolvimento.
- Kubernetes com Ingress, Services, réplicas, probes, recursos, volumes, migrations, Secrets e HPA.
- Simuladores Python, testes de contratos, camadas, migrations e integrações reais.
- Coletor Python de carga concorrente, CSVs por execução e gráficos Matplotlib em PNG/PDF.

## Arquitetura

```mermaid
flowchart LR
    Navegador --> Gateway
    Gateway -->|Página na raiz| ClienteWeb[Cliente web]
    Cliente[Postman ou sensores simulados] --> Gateway[Ingress / Traefik]
    Gateway --> APIs[Três APIs Express]
    APIs -->|Sensores, leituras e tarefas locais| Banco[PostgreSQL / schemas próprios]
    APIs -->|Cache de sensores| Redis
    APIs -->|Publicação confirmada| RabbitMQ
    RabbitMQ -->|Consumo com ACK| Worker
    Worker -->|Salva e consulta alertas| Banco
    APIs -->|GET interno de alertas por HTTP| Worker
```

As APIs usam **Node.js 22, Express 5 e TypeScript**, com **Prisma 6 e PostgreSQL 16**. Cada API roda em seu próprio processo e possui suas tabelas de sensores e leituras. Elas compartilham a instância PostgreSQL, mas cada serviço usa seu próprio schema, usuário e client Prisma. Módulos de infraestrutura ficam em `shared/`.

### Organização do código

As três pastas de API seguem a mesma divisão em camadas:

```text
api-alagamento-inundacao/
api-qualidade-do-ar/
api-transito-e-transporte/
  controllers/             # JSON, respostas e status HTTP
  services/                # Normalização e regras de negócio
  repositories/            # Consultas e gravações
  contracts.ts             # Tipos e validação estrutural
  errors.ts                # Erros conhecidos da API
  app.ts                   # Conexão das camadas e rotas
  index.ts                 # Inicialização e encerramento
shared/
  alertas/                 # Regras, persistência, AMQP e worker
  cache.ts                 # Redis e cache de sensores
  http.ts                  # Tipos HTTP compartilhados
  serialization.ts         # Datas dos modelos para JSON
  validation.ts            # Validações compartilhadas
prisma/
  schema.prisma            # Legado administrativo
  migrations/              # Histórico preservado
  alagamento/              # Modelos/client/migrations próprios
  qualidade-ar/
  transito/
  alertas/
k8s/                       # Manifests da aplicação completa
scripts/k8s/               # Build, geração de Secrets e verificação
tests/                     # Contratos, camadas e integrações
docs/                      # Guias e evidências
```

O fluxo é **rota → controller → service → repository → banco**. Os services recebem repositories por parâmetro, sem depender de Express nem executar consultas Prisma. O JSON chega como `unknown` e é validado antes do uso; datas são serializadas explicitamente nas respostas.

## APIs e rotas

O cliente web fica na **raiz do gateway**, após implantação: Kubernetes `http://localhost:30080/` ou Compose `http://localhost:30090/`. As consultas usam a mesma origem com os prefixos abaixo. O cliente foi validado com as três APIs reais, banco, cache e fila em Compose isolado (APP-06); a atualização do cluster existente continua vinculada ao corte APP-03. Há uma [prévia isolada e instruções de teste](docs/cliente-web.md).

| API | Porta padrão no Compose/local | Base pelo Ingress |
|---|---:|---|
| Alagamento e inundação | 3001 | `http://localhost:30080/alagamento` |
| Qualidade do ar | 3002 | `http://localhost:30080/qualidade-ar` |
| Trânsito e transporte | 3003 | `http://localhost:30080/transito` |

Todas oferecem estas rotas internas:

| Método | Rota | Finalidade |
|---|---|---|
| POST | `/send/sensor` | Cadastrar um equipamento. |
| GET | `/get/sensores` | Listar os equipamentos cadastrados. |
| GET | `/get/alertas` | Consultar alertas somente do domínio da API. |
| GET | `/health/live` | Verificar se o processo responde. |
| GET | `/health/ready` | Verificar a conexão com o banco a cada chamada. |

As rotas de leituras são:

| API | POST | GET |
|---|---|---|
| Alagamento | `/send/alagamento` | `/get/alagamento` |
| Qualidade do ar | `/send/qualidade-ar` | `/get/qualidade-ar` |
| Trânsito | `/send/transito` | `/get/transito` |

No Compose, consulte `http://localhost:3001/get/alagamento`. No Kubernetes, use `http://localhost:30080/alagamento/get/alagamento`: Traefik seleciona a API e remove o primeiro prefixo.

GETs não precisam de body. As consultas de histórico retornam listas. Qualidade do ar também oferece `GET /get/qualidade-ar/media-estacoes`, que calcula média de PM2.5 e quantidade de leituras por estação, com período opcional `de`/`ate`.

Pelo Ingress: `http://localhost:30080/qualidade-ar/get/qualidade-ar/media-estacoes`. Sem datas, consulta as últimas 24 horas; aceita ISO com fuso, início inclusivo e fim exclusivo. Retorna `de`, `ate`, unidade `µg/m³` e lista `estacoes` (vazia quando não há PM2.5 no período). Essa agregação é feita no PostgreSQL, sem cache; o Redis continua atendendo o cadastro de sensores.

Veja [contrato e exemplo da consulta agregada](docs/consulta-agregada.md).

### Contratos OpenAPI e visualizador

Os arquivos autocontidos em [docs/openapi](docs/openapi/README.md) descrevem as 25 operações HTTP das três APIs e do worker, com medidas por tipo, unidades, campos `null`, exemplos, erros e headers `X-Pod`/`X-Versao`. O evento RabbitMQ v1 tem JSON Schema separado. Não há alteração de rotas para servir a documentação nas APIs.

```sh
npm run docs:validate
npm run docs:serve
```

Abra **http://127.0.0.1:3080** e selecione o serviço. O visualizador funciona localmente, sem APIs/banco ativos e sem CDN; envios são feitos pelo Postman/curl. Para importar no Postman, escolha um `*.openapi.json`, configure a base pelo Ingress ou API direta e substitua os IDs ilustrativos pelos retornados no cadastro. O HTTP do worker permanece interno. Veja [instruções, contratos e testes](docs/openapi/README.md).

### Sensores, medidas e unidades

Primeiro cadastre o equipamento e use seu `sensorId` nas leituras. Os IDs são independentes entre domínios. O cadastro de qualidade do ar exige `estacao`; esse texto fica no sensor, sem ser repetido na leitura.

| API | Tipo | Campo da medida | Unidade ou formato |
|---|---|---|---|
| Alagamento | `NIVEL_CORREGO` | `nivelCorregoCm` | cm relativos à referência fixa do ponto |
| Alagamento | `PLUVIOMETRO` | `chuvaAcumuladaMm` | mm nos últimos 60 minutos |
| Alagamento | `NIVEL_VIA` | `nivelAguaViaCm` | cm relativos à referência fixa do ponto |
| Qualidade do ar | `MP25` | `mp25` | PM2.5 em µg/m³ |
| Qualidade do ar | `CO` | `co` | ppm |
| Qualidade do ar | `NO2` | `no2` | µg/m³ |
| Qualidade do ar | `TEMPERATURA` | `temperatura` | °C |
| Trânsito | `RADAR` | `velocidade` | valor numérico de velocidade |
| Trânsito | `GPS` | `posicao` | texto, como `-23.55,-46.63` |
| Trânsito | `OCUPACAO` | `ocupacao` | proporção: `0.80` representa 80% |

Cada POST de leitura recebe **uma única medida**, compatível com o tipo do sensor. As respostas incluem o objeto `sensor`; medidas não utilizadas ficam `null`. Há também uma restrição SQL exigindo exatamente uma medida por registro, índice por sensor/timestamp e proteção contra excluir sensores com leituras.

`timestamp` é obrigatório, informado pelo sensor em ISO 8601 com fuso. O instante é preservado; `createdAt` registra a gravação no banco. Datas inválidas ou sem fuso retornam 400. Janelas sobrepostas de chuva acumulada não devem ser somadas.

### Exemplo no Postman

Configure **Body → raw → JSON** no POST de cadastro:

```http
POST http://localhost:30080/alagamento/send/sensor
```

```json
{
  "nome": "corrego-apresentacao",
  "tipo": "NIVEL_CORREGO"
}
```

Use o ID retornado para enviar a leitura (`1` abaixo é apenas exemplo):

```http
POST http://localhost:30080/alagamento/send/alagamento
```

```json
{
  "sensorId": 1,
  "timestamp": "2026-11-06T12:00:00.000Z",
  "nivelCorregoCm": 180
}
```

Consulte `/alagamento/get/alagamento` e, após o processamento, `/alagamento/get/alertas`. Para qualidade do ar, um cadastro válido é `{"nome":"sensor-mp25","tipo":"MP25","estacao":"estacao-01"}`. O campo correto é `no2`; `no3` e `estacao` são rejeitados no corpo de leituras dessa API.

Status principais: **201** criação, **400** entrada inválida, **404** sensor inexistente, **409** nome duplicado, **500** falha inesperada e **503** readiness indisponível. Mais exemplos no [guia de sensores](docs/sensores.md).

## Cache Redis

`GET /get/sensores` usa uma chave por domínio, compartilhada entre réplicas e válida por **15 segundos**. Quando a chave não existe, o repository consulta PostgreSQL e preenche o cache. Cadastrar um sensor invalida a lista correspondente.

Redis é opcional: se estiver indisponível, a API consulta o banco. A expiração limita a desatualização em falhas de invalidação ou consultas concorrentes. Histórico de leituras e validação de sensor durante a ingestão continuam acessando PostgreSQL.

No Kubernetes, Redis possui uma réplica, sem persistência, com limite de dados de 64 MB e política `allkeys-lru`. O armazenamento pode ser reconstruído. Veja [cache e demonstração](docs/cache.md).

## Fila e alertas assíncronos

| Tipo com regra | Condição | Variável e padrão do worker |
|---|---|---|
| `NIVEL_CORREGO` | Nível maior que 150 cm | `ALERTA_NIVEL_CORREGO_CM=150` |
| `MP25` | PM2.5 maior que 35 µg/m³ | `ALERTA_MP25=35` |
| `OCUPACAO` | Ocupação maior que 0,80 | `ALERTA_OCUPACAO=0.80` |

São limites ilustrativos de demonstração. Igualdade não gera alerta; os demais tipos apenas armazenam leituras. O worker valida limites finitos e não negativos, com ocupação entre 0 e 1.

1. A API salva leitura e `TarefaAlerta` na mesma transação para esses três tipos e responde 201.
2. O publicador da própria API reserva tarefas locais e publica no RabbitMQ; remove somente após confirmação e com token ainda válido.
3. O worker consome as mensagens, aplica a regra e salva alertas somente no schema dele. As APIs consultam seus alertas por HTTP interno.
4. Confirma o processamento com ACK. Em falha, há nova tentativa; a unicidade de `(dominio, leituraId)` impede alertas duplicados.

A fila principal é `aps.alertas.v1`; mensagens inválidas vão para `aps.alertas.invalidos.v1`. Usamos filas duráveis, mensagens persistentes, confirmação do publicador e consumo com `prefetch=1`.

Mantenha **uma réplica do worker** nesta versão. Cada réplica de API publica tarefas de seu domínio com reserva temporária; o worker apenas consome. Há espera de um segundo sem trabalho ou após falhas. Se worker ou RabbitMQ pararem, as APIs continuam salvando leituras e trabalhos no banco. Não há geração retroativa para leituras anteriores à implantação dos alertas.

`GET /get/alertas` retorna `id`, `dominio`, `leituraId`, `sensorId`, `valor`, `limite`, `timestamp` e `createdAt`. O resultado é ordenado por timestamp e ID decrescentes, com `[]` quando não há alertas. Detalhes em [fila e alertas](docs/alertas.md).

## Executar a aplicação completa em Kubernetes

O ambiente de referência é **Docker Desktop com Linux containers, Kubernetes e provisionador kubeadm, com um nó**. Os recursos da aplicação ficam no namespace `aps`; metrics-server fica em `kube-system`. Para preparação local, use Docker Desktop, `kubectl`, Node.js 22 e PowerShell para os scripts existentes.

### Primeira preparação

Na raiz do repositório, em PowerShell:

```powershell
kubectl config use-context docker-desktop
kubectl get nodes
Copy-Item .env.k8s.example .env.k8s
```

Defina uma senha própria em `.env.k8s` e gere os Secrets. Se os arquivos locais já existem, reutilize-os e pule sua criação:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/k8s/gerar-secret.ps1
node scripts/k8s/gerar-secret-fila.mjs
```

O primeiro script gera `k8s/02-secret.local.yaml` somente com usuário/senha administrativos do PostgreSQL; o segundo gera `k8s/02-fila-secret.local.yaml` com senha aleatória para RabbitMQ. Os arquivos reais de ambiente e Secrets locais são ignorados pelo Git. A APP-07 retirou o Secret local da fila do índice, preservando o arquivo no computador; isso não remove versões anteriores do histórico. Preserve credenciais de volumes já inicializados: mudar somente o Secret não altera a senha existente no banco ou broker.

Na revisão APP-03, também são necessários cinco Secrets novos: quatro conexões de runtime e uma de migrations. Com as senhas correspondentes fornecidas pela sessão, execute `node scripts/k8s/gerar-secret-isolamento.mjs`. Esse gerador não lê arquivos de ambiente e não cria usuários no banco. Siga o [procedimento de provisionamento e migração](docs/isolamento-dados.md) antes de iniciar os Deployments novos. Em banco legado, a cópia precisa terminar antes de liberar worker, APIs e HPA.

No macOS/Linux com PowerShell instalado, use `pwsh` no lugar de `powershell`. O [guia Docker](docs/docker-compose.md) também mostra o build direto pela CLI.

### Build e implantação

Os comandos abaixo pressupõem roles/schemas provisionados e o procedimento de corte concluído. `kubectl apply -f k8s/` sozinho não transfere dados do legado. Durante o corte, aplique os recursos em etapas, mantendo aplicações e HPA parados até terminar a cópia e a conferência.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/k8s/build-imagens.ps1
kubectl apply -f k8s/
kubectl wait -n aps --for=condition=complete job/aps-migrate-app06-v1 --timeout=600s
kubectl rollout status deployment/api-alagamento -n aps --timeout=300s
kubectl rollout status deployment/api-qualidade-ar -n aps --timeout=300s
kubectl rollout status deployment/api-transito -n aps --timeout=300s
kubectl rollout status statefulset/fila -n aps --timeout=300s
kubectl rollout status deployment/worker-alertas -n aps --timeout=300s
kubectl rollout status deployment/cliente-web -n aps --timeout=300s
kubectl get pods,svc,ingress,hpa,pvc -n aps
```

O script constrói seis imagens do projeto, incluindo o cliente web. Elas precisam estar disponíveis aos nós; o ambiente de referência usa imagens locais. Outros provisionadores ou clusters podem exigir carregamento das imagens nos nós ou publicação em registry.

| Componente | Imagem | Organização |
|---|---|---|
| Alagamento | `aps-alagamento:app06-v1` | Deployment + Service; 2–10 réplicas |
| Qualidade do ar | `aps-qualidade-ar:app06-v1` | Deployment + Service; 2–10 réplicas |
| Trânsito | `aps-transito:app06-v1` | Deployment + Service; 2–10 réplicas |
| Migrations | `aps-migrate:app06-v1` | Job e initContainers de verificação |
| Worker | `aps-worker:app06-v1` | Deployment + Service interno de health e consulta; uma réplica |
| Cliente web | `aps-cliente:app05-v1` | Deployment + Service, probes de processo/arquivos e caminho `/`; uma réplica |
| PostgreSQL | `postgres:16.14-bookworm` | StatefulSet + Service + PVC de 1 GiB |
| Redis | `redis:8.2.3-alpine` | Deployment + Service; uma réplica |
| RabbitMQ | `rabbitmq:4.3.0-alpine` | StatefulSet + Service + PVC de 1 GiB |
| Gateway | `traefik:v3.7.15` | Deployment + Service NodePort + Ingress |
| Métricas | `registry.k8s.io/metrics-server/metrics-server:v0.9.0` | Métricas para HPA e `kubectl top` |

### Comunicação e disponibilidade

- **Ingress:** entrada única por caminho, com Traefik removendo o prefixo externo e distribuindo tráfego entre endpoints prontos.
- **Services:** nomes internos estáveis, como `banco`, `cache` e `fila`.
- **ConfigMap:** portas, Redis e limites de alerta. Secrets fornecem credenciais; as APIs publicadoras e o worker recebem a conexão AMQP. Cada serviço usa seu próprio Secret SQL; migrations usam credencial separada.
- **Migrations:** o Job aplica mudanças; initContainers das APIs e do worker aguardam sua conclusão antes de iniciar os processos.
- **Probes:** startup acompanha a inicialização; liveness verifica o processo; readiness das APIs consulta o banco a cada chamada. No worker, readiness verifica banco e RabbitMQ.
- **Recursos:** requests e limits de CPU/memória em todos os containers, incluindo initContainers e Job.
- **RollingUpdate:** APIs usam `maxUnavailable: 0`, `maxSurge: 1`, `minReadySeconds: 5` e espera de cinco segundos no `preStop`.
- **HPA:** cada API varia entre 2 e 10 réplicas, com alvo médio de 60% do request de CPU. As APIs pedem `100m` de CPU: o alvo corresponde a aproximadamente `60m` por pod. O crescimento permite uma réplica por 30 segundos; a redução tem estabilização de 120 segundos e retira uma por 60 segundos.
- **Persistência:** PostgreSQL e RabbitMQ têm volumes retidos; Redis guarda apenas cache reconstruível. Os volumes do Kubernetes são separados do Compose.

Os Deployments das APIs deixam a quantidade de réplicas sob controle do HPA. A implantação local com um único nó, banco e broker únicos não oferece tolerância à perda da máquina inteira.

### Acesso e acompanhamento

No Docker Desktop da demonstração, use `http://localhost:30080` com os prefixos das APIs. Alternativamente:

```sh
kubectl port-forward -n aps service/aps-gateway 8080:80
```

Mantenha o terminal aberto e use `http://localhost:8080/alagamento`, `/qualidade-ar` ou `/transito`. O acesso continua passando pelo Ingress.

```sh
kubectl top pods -n aps
kubectl get hpa -n aps
kubectl logs -n aps deployment/aps-gateway --tail=30
kubectl logs -n aps deployment/worker-alertas --tail=30
```

Os logs JSON de Traefik mostram o backend em `ServiceAddr`, permitindo associar requisições aos IPs dos pods. O roteiro completo está em [Kubernetes](docs/kubernetes.md).

## Executar com Docker Compose

O Compose reúne **PostgreSQL, provisionamento, migrations, três APIs, Redis, RabbitMQ, worker, cliente web e gateway Traefik**. Todos se comunicam pelos nomes dos serviços. O [guia completo](docs/docker-compose.md) explica configuração, saúde, volumes e teste isolado.

Na primeira configuração, copie `.env.example` para `.env` e substitua os marcadores de senha, mantendo as URLs correspondentes. Preserve a configuração de um volume existente. Em banco vazio, o job `provisionar` prepara contas/schemas antes das migrations. Banco legado com tabelas em `public` exige antes [backup, migração e conferência](docs/isolamento-dados.md); a subida não copia dados automaticamente.

```sh
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 240
docker compose ps -a
docker compose logs --tail=50 provisionar migrate
```

Os jobs devem encerrar com código zero; serviços contínuos devem estar saudáveis. Clientes curl opcionais usam o perfil `verificacao`.

O navegador acessa `http://localhost:30090/` e consulta `/alagamento`, `/qualidade-ar` e `/transito` na mesma origem. As portas diretas padrão são PostgreSQL 5433, APIs 3001/3002/3003, Redis 6380 e RabbitMQ 5673, publicadas somente em `127.0.0.1`. O worker é interno, em `worker-alertas:3004`. Portas do host são configuráveis em `.env.example`.

Os Dockerfiles usam Node.js 22.23.5, múltiplos estágios, `npm ci`, geração dos clients Prisma, compilação para `dist/`, remoção de dependências de desenvolvimento no runtime das APIs/worker e usuário `node`. O contexto de build é a raiz. APIs, worker e migrador usam tags `app06-v1` no Compose; cliente usa `app05-v1`. Os manifestos Kubernetes foram alinhados às mesmas tags na APP-07; a implantação/corte no cluster existente continua sendo uma operação separada.

`docker compose down` preserva `aps-db-data` e `aps-fila-data`. Leituras, alertas e mensagens duráveis sobrevivem à recriação; Redis é reconstruível. O teste `npm run test:compose -- --suite --navegador` valida a pilha real em projeto, portas e volumes exclusivos, sem importar o `.env` real.

## Desenvolvimento local e simuladores

Para rodar as APIs fora dos containers, configure as URLs de cada serviço para `localhost`, `REDIS_URL`, `RABBITMQ_URL` e `ALERTAS_URL` conforme [isolamento de dados](docs/isolamento-dados.md). Prepare a configuração Compose do guia anterior. Na alternativa abaixo, somente banco/cache/fila ficam em Docker; APIs e worker serão iniciados no host. Não execute simultaneamente as APIs do Compose nas mesmas portas.

```sh
npm ci
docker compose up -d --wait db cache fila
docker compose run --rm migrate
npm run build
```

O job de migration aguarda o provisionamento; a mesma guarda de banco legado se aplica. O comando `npm run db:migrate` direto no host exige roles/schemas preparados e quatro URLs de migration exportadas na sessão.

Inicie em terminais separados:

```sh
npm run dev:alagamento
npm run dev:qualidade-ar
npm run dev:transito
```

Com Redis configurado em `REDIS_URL`, o cache é habilitado. Para processar alertas localmente, configure também RabbitMQ em `RABBITMQ_URL` e inicie `npm run dev:worker`. Após build, o comando de produção é `npm run start:worker`. O health do worker usa `WORKER_PORT`, padrão 3004, e fica interno no Kubernetes.

Os simuladores usam apenas a biblioteca padrão do Python 3:

```sh
python3 api-alagamento-inundacao/req.py
python3 api-qualidade-do-ar/req.py
python3 api-transito-e-transporte/req.py
```

Eles cadastram ou reutilizam sensores, verificam conflitos e enviam uma leitura por tipo: três de alagamento, quatro de qualidade do ar e três de trânsito. Cada envio gera o timestamp atual com fuso UTC. Não são geradores de carga.

Para apontar ao Kubernetes, defina `API_URL` com o prefixo correto. Exemplo em bash/zsh:

```sh
API_URL=http://localhost:30080/alagamento python3 api-alagamento-inundacao/req.py
```

No PowerShell, defina `$env:API_URL` antes de executar Python. Para as demais APIs, use `/qualidade-ar` ou `/transito`. O script [carga.mjs](scripts/k8s/carga.mjs) é separado e gera requisições HTTP concorrentes para demonstrações de infraestrutura.

## Configuração de ambiente

| Variável | Uso |
|---|---|
| `DATABASE_URL` | Conexão Prisma específica do processo, com usuário e schema próprios. |
| `ALAGAMENTO_DATABASE_URL`, `QUALIDADE_AR_DATABASE_URL`, `TRANSITO_DATABASE_URL`, `ALERTAS_DATABASE_URL` | URLs distintas para iniciar os serviços no mesmo host. |
| `MIGRATION_DATABASE_URL_*` | URLs de cada schema para `aps_migracao`; exigidas no deploy de migrations. |
| `ADMIN_DATABASE_URL` | Administração explícita de roles, cópia e retorno; não usada pelos processos de runtime. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | Preparação do banco/Compose; Kubernetes usa ConfigMap e Secret. |
| `DB_PORT`, `ALAGAMENTO_API_PORT`, `QUALIDADE_AR_API_PORT`, `TRANSITO_API_PORT`, `REDIS_PORT`, `AMQP_PORT` | Portas publicadas no loopback pelo Compose. |
| `COMPOSE_*_DATABASE_URL`, `COMPOSE_RABBITMQ_URL` | Conexões internas para `db:5432` e `fila:5672`. |
| `RABBITMQ_DEFAULT_USER`, `RABBITMQ_DEFAULT_PASS` | Credenciais de inicialização de um volume novo do broker. |
| `COMPOSE_LEGADO_MIGRADO` | Padrão 0; somente 1 após migração manual e conferência do legado. Não copia dados. |
| `GATEWAY_PORT` | Entrada HTTP do cliente e APIs no Compose; padrão 30090. |
| `PORT` | Porta do processo de cada API; os padrões são 3001, 3002 e 3003. |
| `REDIS_URL` | Cache opcional das APIs; vazio desabilita. |
| `RABBITMQ_URL` | Conexão exigida pelos publicadores das APIs e pelo consumidor do worker. |
| `ALERTAS_URL` | Endereço HTTP interno do worker para as APIs consultarem alertas. |
| `WORKER_PORT` | Porta HTTP interna de health e consulta do worker. |
| `ALERTA_NIVEL_CORREGO_CM`, `ALERTA_MP25`, `ALERTA_OCUPACAO` | Limites usados na inicialização do worker. |
| `API_URL` | Destino dos simuladores Python. |

Modelos: [.env.example](.env.example) para desenvolvimento/Compose e [.env.k8s.example](.env.k8s.example) para preparar as credenciais do banco no Kubernetes. Os limites do cluster ficam em [01-configmap.yaml](k8s/01-configmap.yaml); alterações nas variáveis exigem reiniciar os processos correspondentes.

## Banco, migrations e compatibilidade

Os schemas atuais ficam em `prisma/alagamento`, `prisma/qualidade-ar`, `prisma/transito` e `prisma/alertas`. Cada API possui sensores, leituras e tarefas locais; somente o worker acessa `Alerta`. Os nomes de sensores são únicos dentro de seu cadastro. A estação pertence a `SensorQualidadeAr`. O [schema anterior](prisma/schema.prisma) permanece para administração e testes históricos.

O histórico de [migrations](prisma/migrations) inclui a separação de sensores, os tipos `NIVEL_CORREGO`, `PLUVIOMETRO` e `NIVEL_VIA`, a correção de `NO3/no3` para `NO2/no2`, a estação no cadastro e a criação aditiva de tarefas/alertas. As migrations antigas permanecem versionadas. As restaurações recentes preservam dados existentes; detalhes dos cadastros legados estão no [guia de sensores](docs/sensores.md).

`npm run db:migrate` aplica os quatro históricos novos com `prisma migrate deploy` e grants explícitos; exige roles/schemas previamente provisionados e as quatro URLs de migration na sessão. `npm run db:generate` gera os clients; `npm run build` gera, compila e copia os clients para `dist`. Gerar clients não altera tabelas nem copia dados. Consulte [isolamento e migração](docs/isolamento-dados.md) para instalação, cópia e retorno.

## Carga e gráficos de desempenho

O novo coletor envia leituras para as três APIs pelo Ingress, cadastra sensores próprios antes da medição e consulta o Kubernetes somente para observar réplicas e HPA. O perfil padrão dura 30 segundos com concorrência 2 por API. Os dados gerados permanecem identificados no banco.

Com Python 3.9 ou superior, prepare um ambiente virtual e instale as dependências:

~~~sh
python3 -m venv .venv-desempenho
source .venv-desempenho/bin/activate
python -m pip install -r scripts/desempenho/requirements.txt
python scripts/desempenho/carga.py
~~~

Depois, use a pasta indicada pelo coletor:

~~~sh
python scripts/desempenho/graficos.py evidencias/desempenho/ID_DA_EXECUCAO
~~~

São gerados P50/P95/P99 de respostas válidas, sucessos e falhas por segundo, taxa de erros e réplicas desejadas/prontas, além de gráficos por número de trabalhadores e PDF consolidado. O coletor registra X-Pod/X-Versao, CPU/memória de todos os pods, série por segundo com horário UTC e resumo por degrau/repetição.

O perfil base usa degraus 1, 2, 4, 8, 16, 32 e 64, 25 segundos cada, 5 de aquecimento descartados e três repetições. Exige uma réplica das três APIs, HPA removido e imagens atualizadas com X-Pod; **o script só verifica, não prepara nem altera o cluster**. É possível encerrar a sequência antes quando a saturação já apareceu, registrando a justificativa. Para o procedimento, veja [linha de base e evidências](docs/desempenho.md#linha-de-base-da-etapa-4).

Cada repetição é executada separadamente. Antes de iniciá-la, o coletor exige prontidão estável pelo Ingress e CPU de até 100m nas APIs, gateway e banco durante 20 segundos contínuos; o prazo padrão de recuperação é 180 segundos. Essa espera fica fora da medição e é registrada em `recuperacao.csv`. O consolidado preserva também os CSVs originais em `repeticao-1/`, `repeticao-2/` e `repeticao-3/`.

~~~sh
# Somente depois de preparar a linha de base conforme o guia:
python scripts/desempenho/carga.py --api alagamento --perfil base
# Consulta de sensores, com cadastro estável e cache:
python scripts/desempenho/carga.py --api alagamento --metodo GET -c 8 -d 20
# Gerar e copiar evidências escolhidas para uma pasta versionável:
python scripts/desempenho/graficos.py evidencias/desempenho/ID_DA_EXECUCAO --publicar evidencias/base/ID_DA_EXECUCAO
~~~

O perfil progressivo continua disponível separadamente, com HPA permitido. A validação curta não comprova capacidade máxima ou crescimento automático. CSVs brutos são preservados e a análise não inventa gargalos: candidatos a degradação são indicativos para revisar as medições. Veja [instalação no Windows, perfis, arquivos e interpretação](docs/desempenho.md).

A [campanha revisada da Etapa 4, de 13/11/2026](evidencias/base/etapa4-estavel-20261113T174139Z/README.md) inclui distribuição por pod, três repetições POST/GET com recuperação controlada, gráficos, CSVs e evidência de CPU/throttling. O GET mede a agregação real de PM2.5 por estação, sem cache e com período fixo. A degradação apareceu nos primeiros degraus; a sequência encerrou em oito trabalhadores por API. Os dados apontam o gateway como gargalo dominante dos POSTs e o banco na consulta agregada. As APIs estão na imagem `etapa4-v2`; os três HPAs e duas réplicas por API foram restaurados.

O [guia de preenchimento da ficha da Etapa 4](docs/project/ficha-etapa4-preenchimento.md) relaciona os 13 itens às evidências e traz os números da demonstração. Revise o `.gitignore` ao selecionar resultados para inclusão no Git; as pastas locais de carga são ignoradas.

### Experimentos da Etapa 5

A [campanha corrigida](docs/experimentos-corrigidos.md) prepara um laboratório kind independente: `aps-corrigida`, três nós, dados próprios e gateway `http://localhost:30082`. A preparação usa os quatro schemas/usuários e imagens atuais. O runner passa a incluir linha de base, escala manual 1/2/4/8, HPA, exclusão de pod/drenagem, rolling update/undo e cache, com três repetições por padrão e recuperação entre condições.

```sh
# Procedimento futuro da APP-10, após piloto e declaração do protocolo:
python scripts/desempenho/preparar_etapa5.py
python scripts/desempenho/experimentos.py --repeticoes 3
```

O kubeconfig exclusivo fica em `.local/experimentos-corrigidos/kubeconfig`. A coleta registra hardware/versões, commit, imagens, recursos, seed e dataset, sem somar nós kind como máquinas físicas independentes. Substituição de repetição inválida exige motivo e preserva os brutos anteriores. A [análise APP-09](docs/analise-campanha.md) já consolida repetições/tentativas, confere compatibilidade, calcula mediana/faixa e percentis nas amostras brutas e exporta CSVs/PNG/PDF rastreáveis. Esses ensaios reais ainda não foram executados na revisão atual.

O [procedimento anterior da Etapa 5](docs/experimentos-etapa5.md) e as campanhas abaixo são históricos; não validam a arquitetura corrigida.

A [campanha validada de 13 e 14/11/2026](evidencias/etapa5/etapa5-validada-20261114T172648Z/README.md) reúne os cinco experimentos. Veja a [ficha preenchida](output/pdf/ficha-etapa5-preenchida.pdf) e o [resumo para o grupo](docs/project/status-etapa5.md). O HPA chegou a dez réplicas prontas; rolling update/undo tiveram zero falhas, e o ensaio sem preStop registrou 16. Os arquivos selecionados passaram na auditoria dos relógios e preservam sua origem; commit/envio continuam pendentes de revisão do grupo.

Para testar os scripts sem cluster:

~~~sh
python -m unittest discover -s tests -p 'test_desempenho.py' -v
~~~

## Testes e verificações

| Comando | Verificação |
|---|---|
| `npm run build` | Geração do Prisma Client e compilação. |
| `npm run typecheck` | Contratos e casos esperados de erro TypeScript. |
| `npm run db:validate` | Validação do schema Prisma. |
| `npm run test:alagamento` | Contratos, services, controllers e migration de alagamento. |
| `npm run test:qualidade-ar` | Contratos, services, controllers e migration de qualidade do ar. |
| `npm run test:transito` | Contratos, services e controllers de trânsito. |
| `npm run test:cache` | Cache, invalidação, isolamento, expiração e transporte Redis. |
| `npm run test:alertas` | Regras, configuração, mensagens, migration e integração de alertas. |
| `npm run docs:validate` | Estrutura OpenAPI, referências, JSON Schema e exemplos, sem serviços externos. |
| `npm run docs:serve` | Visualizador Swagger local na porta 3080. |
| `npm run test:openapi` | Schemas, inventário de rotas e conformidade HTTP; PostgreSQL descartável com TEST_ADMIN_DATABASE_URL. |
| `npm run test:cliente` | Caminhos, respostas, servidor estático e ligação dos manifestos. |
| `npm run test:cliente:e2e` | Navegador real contra laboratório Docker/Traefik com APIs simuladas; veja docs/cliente-web.md. |
| `npm run test:compose:config` | Estrutura do Compose e guardas de preparação do banco, sem conexão SQL. |
| `npm run infra:validate` | Arquivos privados fora do índice, recursos, probes, imagens, Secrets referenciados e HPA nos YAMLs públicos. |
| `npm run test:infra` | Guardas da auditoria e geração de Secrets com dados sintéticos, sem alterar arquivos locais reais. |
| `npm run test:compose -- --suite --navegador` | Pilha completa real isolada, suíte com PostgreSQL/Redis/RabbitMQ e cliente no navegador. |
| `npm run dev:cliente` | Servidor estático local na porta 8080; consultas exigem gateway. |
| `npm run test:app09` | Análise com dados conhecidos: percentis, ganho pareado, metadados, exclusões, exportação e renderização simulada. |
| `npm run test:app08` | HTTP local e snapshots simulados: metadados, versões, lacunas, repetições e substituição sem alterar cluster. |
| `npm run test:isolamento` | Clientes HTTP/AMQP, migração, permissões e concorrência das outboxes. |
| `npm test` | Build, tipos e suíte completa, com arquivos em sequência. |

As suítes podem rodar sem serviços externos, ignorando integrações cujas variáveis não estão definidas. Teste ignorado não significa integração aprovada. Na revisão APP-03, testes HTTP/SQL criam bancos descartáveis com as quatro contas de runtime.

| Variável de teste | Requisito |
|---|---|
| `TEST_ADMIN_DATABASE_URL` | Administrador de instância PostgreSQL exclusiva de testes; cria/remove bancos aleatórios e provisiona papéis de teste. |
| `TEST_DATABASE_URL` | PostgreSQL exclusivo para testes históricos de migrations em schemas temporários. |
| `TEST_REDIS_URL` | Instância Redis exclusiva; o teste limpa suas chaves de sensores. |
| `TEST_RABBITMQ_URL` | Broker/vhost exclusivo; a integração de alertas limpa suas filas. Requer também `TEST_ADMIN_DATABASE_URL`. |

Para a suíte completa sem testes ignorados, prepare PostgreSQL, Redis e RabbitMQ exclusivos e configure as quatro variáveis. Exemplo em bash/zsh, substituindo usuários, senhas e endereços de teste:

```sh
export TEST_DATABASE_URL='postgresql://USUARIO:SENHA@localhost:5433/aps_test'
export TEST_ADMIN_DATABASE_URL='postgresql://ADMIN:SENHA@localhost:5433/postgres?schema=public'
export TEST_REDIS_URL='redis://localhost:16379'
export TEST_RABBITMQ_URL='amqp://USUARIO:SENHA@localhost:15673?heartbeat=5'
npm test
```

No PowerShell, variáveis de ambiente usam `$env:NOME = 'valor'`. A fixture aplica as migrations novas nos bancos descartáveis. Use somente instâncias exclusivas para essas integrações.

A cobertura inclui os dez tipos de sensor, normalização, nomes duplicados, sensor inexistente, medidas incompatíveis/misturadas, timestamps, serialização, integridade SQL, rollback de leitura/trabalho, limites de alerta, reentrega, idempotência e isolamento dos domínios.

### Validações registradas e pendências da apresentação

A última execução completa registrada em **05/11/2026 teve 131 testes aprovados, sem falhas nem casos ignorados**, com PostgreSQL, Redis e RabbitMQ exclusivos de testes. Build e tipos também passaram. No cluster, foram conferidos cache, worker parado, interrupção/recuperação do RabbitMQ, reenvio sem alertas duplicados e preservação dos dados existentes. A revisão final do worker repetiu as verificações de mensagens inválidas. Veja [alertas](docs/alertas.md) e [cache](docs/cache.md).

Para fechar as evidências atuais da ficha de Kubernetes, ainda é necessário registrar:

- Dez requisições pelo Ingress identificando diferentes pods pelos logs.
- Tempo de substituição de um pod de API excluído.
- Persistência ao recriar o pod do PostgreSQL e readiness sem reinícios ao parar o banco.
- Escala manual para quatro réplicas, coordenada com o HPA.
- Aumento automático acima das duas réplicas iniciais sob carga.

O script [testar.mjs](scripts/k8s/testar.mjs) cobre verificações de infraestrutura e **interrompe temporariamente o banco**, recria pods e gera carga. Planeje sua execução em ambiente de demonstração/testes e a restauração dos serviços.

Os [resultados de 17/10/2026](docs/resultados-testes.md) e o [JSON daquela execução](docs/evidencias-etapa3.json) são evidências históricas da `etapa3-v1`, com configuração de HPA diferente da atual. Eles não substituem a nova demonstração. A disponibilidade das APIs depende de o cluster estar ligado; os testes de aplicação também não substituem as verificações de infraestrutura.
