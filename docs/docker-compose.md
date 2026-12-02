# Pilha completa com Docker Compose

O Compose executa a aplicação inteira em uma máquina: cliente web, gateway Traefik, três APIs, PostgreSQL, Redis, RabbitMQ e worker de alertas. A comunicação interna usa nomes de serviço. Não depende de um Kubernetes ativo.

## Serviços e inicialização

| Serviço | Responsabilidade |
|---|---|
| `db` | PostgreSQL com quatro schemas e usuários separados. |
| `provisionar` | Job que prepara contas/schemas em banco vazio; valida a reutilização em banco já preparado. |
| `migrate` | Job que aplica as quatro migrations e permissões. |
| `cache` | Redis compartilhado pelas APIs; cache reconstruível. |
| `fila` | RabbitMQ para entrega assíncrona de eventos e fila de mensagens inválidas. |
| `worker-alertas` | Consome eventos, salva alertas e oferece consulta HTTP interna. |
| `api-alagamento`, `api-qualidade-ar`, `api-transito` | Cadastro, ingestão e consultas; cada uma usa seu usuário/schema. |
| `cliente-web` | Página de consulta, sem credenciais ou acesso SQL. |
| `gateway` | Serve a página na raiz e encaminha os três prefixos às APIs. |

São nove serviços contínuos e dois jobs de inicialização. Os clientes curl opcionais pertencem ao perfil `verificacao`.

```text
db saudável → provisionar concluído → migrate concluído
fila saudável + migrations → worker saudável
worker + cache + fila saudáveis + migrations → APIs saudáveis
cliente + APIs saudáveis → gateway
```

Essas dependências organizam a subida. Depois disso, os processos tratam reconexões. O Docker marca saúde e reinicia processos encerrados conforme a política configurada; uma marcação `unhealthy`, sozinha, não reinicia um container nem retira automaticamente seu endereço do DNS.

## Preparar a configuração

Requer Docker com Compose v2. Na primeira configuração, copie `.env.example` para `.env`; preserve um arquivo existente:

```sh
cp .env.example .env
```

No PowerShell, use `Copy-Item .env.example .env`. Edite localmente as credenciais. O arquivo de exemplo contém somente marcadores; não é uma configuração de produção.

- As cinco senhas de migration/runtime precisam ter pelo menos 12 caracteres e ser diferentes da administrativa.
- Cada `COMPOSE_*_DATABASE_URL` deve usar a mesma senha da variável correspondente, usuário correto, host `db:5432`, banco `POSTGRES_DB` e seu schema. As quatro URLs de migration usam `aps_migracao`.
- Codifique caracteres reservados das senhas nas URLs. Não substitua a senha literal nas variáveis `*_DB_PASSWORD` por sua forma codificada.
- `COMPOSE_RABBITMQ_URL` usa `fila:5672` e deve corresponder a `RABBITMQ_DEFAULT_USER`/`RABBITMQ_DEFAULT_PASS`.
- As URLs sem `COMPOSE_` apontam ao host para desenvolvimento. Não são os endereços internos dos containers.

Somente o banco e o job de provisionamento recebem a conta administrativa. Migrations recebem a conta de migration; APIs e worker recebem apenas suas próprias URLs SQL. A conexão interna do worker é `http://worker-alertas:3004`, sem publicação dessa porta no host.

### Banco novo e banco existente

Em banco vazio, `provisionar` cria roles/schemas em transação e confere os logins antes de liberar migrations. Em estrutura completa já existente, valida contas e ownership sem trocar senhas ou copiar leituras. Estrutura parcial ou privilégios incompatíveis interrompem a subida.

Uma tabela em `public` bloqueia a preparação automática com `BANCO_LEGADO`. Para dados anteriores à separação, siga primeiro o [procedimento de backup, migração e conferência](isolamento-dados.md). Somente depois dessa conferência use `COMPOSE_LEGADO_MIGRADO=1` para reutilizar as estruturas já preparadas. Essa opção não faz a migração nem autoriza substituir dados.

Alterar `POSTGRES_PASSWORD` ou as credenciais padrão do RabbitMQ no arquivo não troca senhas já gravadas em volumes existentes. Divergências exigem administração das contas, mantendo os dados.

## Construir e iniciar

Na raiz do repositório:

```sh
docker compose config --quiet
docker compose up --build -d --wait --wait-timeout 240
docker compose ps -a
docker compose logs --tail=50 provisionar migrate
```

`config --quiet` valida sem imprimir a configuração resolvida. Os dois jobs devem terminar com código zero; os serviços contínuos devem estar saudáveis.

| Acesso pelo host | Padrão |
|---|---|
| Cliente e gateway | `http://localhost:30090/` |
| Alagamento pelo gateway | `http://localhost:30090/alagamento` |
| Qualidade do ar pelo gateway | `http://localhost:30090/qualidade-ar` |
| Trânsito pelo gateway | `http://localhost:30090/transito` |
| APIs diretas | Portas 3001, 3002 e 3003 |
| PostgreSQL | `localhost:5433` |
| Redis | `localhost:6380` |
| RabbitMQ AMQP | `localhost:5673` |

As portas publicadas ficam restritas ao loopback (`127.0.0.1`) e são configuráveis no exemplo. O navegador consulta as APIs pelo gateway, na mesma origem da página. Não há painel administrativo do RabbitMQ publicado.

```sh
curl -i http://localhost:30090/alagamento/health/live
curl -i http://localhost:30090/alagamento/health/ready
curl -i http://localhost:30090/alagamento/get/sensores
docker compose logs --tail=50 api-alagamento worker-alertas
```

Readiness das APIs consulta seu banco a cada chamada; liveness verifica o processo. Readiness do worker depende também do consumidor conectado à fila. Com o broker fora, APIs continuam aceitando leituras com tarefas locais; publicam quando a fila retorna. Os alertas já persistidos podem continuar disponíveis pelo HTTP do worker, mesmo que sua readiness esteja em 503: o Compose não tem o filtro de endpoints de um Service Kubernetes.

Verificações curl internas opcionais:

```sh
docker compose --profile verificacao run --rm client-alagamento
docker compose --profile verificacao run --rm client-qualidade-ar
docker compose --profile verificacao run --rm client-transito
```

## Imagens e persistência

| Componente | Versão/tag desta revisão |
|---|---|
| Base Node dos Dockerfiles | `node:22.23.5-bookworm-slim` |
| PostgreSQL | `postgres:16.14-bookworm` |
| Redis | `redis:8.2.3-alpine` |
| RabbitMQ | `rabbitmq:4.3.0-alpine` |
| Gateway | `traefik:v3.7.15` |
| APIs, worker e migrador próprios | `app06-v1` |
| Cliente web | `aps-cliente:app05-v1` |

Os Dockerfiles mantêm múltiplos estágios, `npm ci`, compilação e usuário `node`. O estágio de migration conserva as ferramentas necessárias. As imagens de runtime das APIs/worker removem dependências de desenvolvimento. Contexto de build é a raiz; `.dockerignore` exclui configurações privadas, evidências, resultados e ambientes virtuais.

PostgreSQL usa `aps-db-data`; RabbitMQ usa `aps-fila-data`, com nome de nó estável `rabbit@fila`. Redis não persiste: suas chaves são recriadas pelas consultas. O prefixo real dos volumes depende do nome do projeto Compose.

```sh
docker compose stop
docker compose start
# Remover containers/rede, mantendo os volumes:
docker compose down
# Subir novamente com os mesmos dados/configuração:
docker compose up -d --wait --wait-timeout 240
```

O procedimento normal não remove volumes. Volumes do Compose são independentes dos volumes do Kubernetes. A APP-07 alinhou as referências dos manifests às imagens do Compose; isso não atualiza o cluster. O corte do banco existente e a implantação seguem o procedimento de infraestrutura.

## Teste automatizado isolado

Com as dependências Node instaladas, execute:

```sh
npm run test:compose:config
npm run test:compose -- --suite --navegador
```

O primeiro comando verifica estrutura e guardas sem conectar a um banco. O segundo cria um projeto `aps-app06-<id>`, credenciais sintéticas próprias, volumes exclusivos e portas aleatórias de loopback. Não importa o `.env` real nem altera o contexto Kubernetes. `--suite` executa build, tipos e testes com PostgreSQL exclusivo das fixtures, Redis DB1 e vhost RabbitMQ dedicado. O segundo PostgreSQL existe somente no teste: roles são globais por instância e não devem ser alteradas pelas fixtures no banco da aplicação.

`--navegador` requer Chrome instalado e abre um perfil temporário de automação, sem usar perfis pessoais. Confere a página com as APIs reais e gera capturas desktop/móvel. O fluxo verifica dez tipos, cache, alertas, reentrega, mensagens inválidas, indisponibilidade e recuperação, além de persistência após recriar a pilha.

Resultados sanitizados ficam em `output/compose/<projeto>/`: `resumo.json`, `comandos.log`, `suite-node.log` quando solicitado, rede e capturas do navegador. Configuração sintética privada fica em `.local/compose/<projeto>/`. Ambas as pastas são ignoradas no Git. O encerramento padrão remove os containers e conserva volumes; portanto, o endereço registrado no resumo é histórico. Use `--manter` para deixar apenas esse laboratório em execução e revisar o endereço exibido no resumo. Para encerrá-lo depois, reutilize seu nome/arquivos explicitamente:

```sh
docker compose --env-file .local/compose/PROJETO/ambiente.env -p PROJETO \
  -f docker-compose.yml -f .local/compose/PROJETO/teste.yaml down
```

Esse teste funcional não substitui os seis experimentos de desempenho no Kubernetes.
