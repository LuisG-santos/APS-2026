# Cliente web para consultar as APIs

A APP-05 acrescenta uma página responsiva em HTML, CSS e JavaScript para consultar sensores, leituras e alertas dos três domínios. O navegador usa somente GETs na mesma origem do gateway, sem credenciais, URLs de serviços internos ou configuração de CORS.

## Funcionamento

1. Escolha alagamento, qualidade do ar ou trânsito.
2. Escolha sensores, leituras ou alertas. A seleção inicia a consulta.
3. Use **Atualizar dados** para consultar novamente. Não há polling automático.

A tela distingue carregamento, resposta vazia, erro HTTP, erro de conexão, timeout de dez segundos e JSON incompatível. Mudar de domínio cancela o pedido anterior; uma resposta atrasada não pode substituir os resultados da nova seleção. Dados da API são escritos com `textContent`, sem interpretação como HTML.

Os sensores são ordenados por nome e ID; leituras e alertas, por timestamp e ID decrescentes. A ordenação ocorre no cliente, sem mudar o contrato das APIs. A tabela exibe até **100 registros**, com aviso explícito quando houver mais. A API continua retornando o histórico completo; esse limite evita criar milhares de linhas no navegador, mas não reduz o JSON transferido. Datas aparecem no horário do dispositivo, enquanto a API mantém o instante UTC.

As medidas incluem suas unidades. Sensores de qualidade do ar mostram a estação; leituras identificam o sensor e os instantes da medição/gravação; alertas mostram valor, limite usado e leitura de origem. O rodapé da consulta mostra `X-Pod` e `X-Versao`, quando disponíveis, ajudando a demonstrar qual instância respondeu.

Em telas pequenas, os controles se empilham e a tabela permite rolagem horizontal. O cliente não cadastra sensores nem envia leituras: use os simuladores ou Postman para essa parte. Não há autenticação, gráficos ou alterações de regras de alerta nesta entrega.

## Caminhos pelo gateway

| Consulta | Alagamento | Qualidade do ar | Trânsito |
| --- | --- | --- | --- |
| Sensores | `/alagamento/get/sensores` | `/qualidade-ar/get/sensores` | `/transito/get/sensores` |
| Leituras | `/alagamento/get/alagamento` | `/qualidade-ar/get/qualidade-ar` | `/transito/get/transito` |
| Alertas | `/alagamento/get/alertas` | `/qualidade-ar/get/alertas` | `/transito/get/alertas` |

O endereço da página define automaticamente a origem das requisições. Em Kubernetes, a página fica em `http://localhost:30080/`; no Compose, em `http://localhost:30090/` por padrão. Outro host/porta funciona sem recompilar o JavaScript. O navegador nunca consulta diretamente `api-alagamento:3001`, PostgreSQL, Redis, RabbitMQ ou o worker.

## Estrutura e imagem

```text
cliente-web/
  public/index.html    # Estrutura e controles
  public/styles.css    # Layout responsivo
  public/app.mjs       # Consultas, validação e apresentação
  server.mjs           # Arquivos estáticos e health
  Dockerfile
gateway/
  traefik.yaml         # Entrypoints e file provider do Compose
  dynamic.yaml         # Roteamento da página e das APIs
```

O servidor usa a biblioteca padrão do Node.js, sem dependências de runtime. A imagem `aps-cliente:app05-v1` usa Node.js 22, dois estágios (verificação dos arquivos e runtime), usuário `node` e porta 8080. Copia somente o servidor e os arquivos públicos; não leva código das APIs, clients Prisma, documentação ou configurações de banco.

`GET /health/live` verifica o processo; `GET /health/ready` verifica o acesso aos arquivos públicos a cada chamada. O cliente não consulta as APIs na readiness: uma API indisponível deve ser informada na tela, sem retirar o servidor estático inteiro de serviço. O servidor aceita somente GET/HEAD nos arquivos declarados e não publica a raiz do repositório.

## Kubernetes

[14-cliente-web.yaml](../k8s/14-cliente-web.yaml) define Deployment e Service, uma réplica, RollingUpdate, probes distintas, CPU/memória, execução não-root e filesystem somente leitura. Não recebe Secret ou conexão SQL. [08-gateway.yaml](../k8s/08-gateway.yaml) mantém os três prefixos de API e adiciona `/` para `cliente-web:8080`. A remoção de prefixo existente continua aplicável às APIs.

O script [build-imagens.ps1](../scripts/k8s/build-imagens.ps1) passa a construir também o cliente. Para construir apenas essa imagem:

```sh
docker build -f cliente-web/Dockerfile --target runtime -t aps-cliente:app05-v1 .
```

Após concluir o corte/validação da APP-03 e preparar as imagens nos nós, o grupo pode aplicar o Deployment/Service do cliente e a atualização do gateway no contexto de destino revisado. O caminho público será `/`. O desenvolvimento da APP-05 **não aplicou manifestos nem migrou o banco/cluster existente**. Validar no ambiente final o navegador, a aba de rede, a saúde e a alternância entre domínios antes de encerrar o aceite operacional.

## Docker Compose

O Compose agora inclui `cliente-web` e um gateway Traefik com os mesmos prefixos das APIs. `GATEWAY_PORT`, exemplificado em `.env.example`, tem padrão 30090 para evitar disputa com o NodePort 30080 do Kubernetes. O gateway aguarda saúde do cliente e das três APIs; configurações públicas são montadas como somente leitura, sem acesso ao socket Docker.

**A pilha ainda é parcial até a APP-06:** Redis, RabbitMQ e worker não são iniciados pelo Compose atual. O provisionamento de contas/schemas e a migração da APP-03 continuam pré-requisitos. Não executar a subida sobre o banco anterior sem seguir [isolamento-dados.md](isolamento-dados.md). As URLs externas de broker/worker precisam estar configuradas enquanto a pilha não for completada.

`npm run dev:cliente` serve apenas os arquivos estáticos na porta 8080. Consultas necessitam do gateway; abrir essa porta diretamente não cria proxy para as APIs. Os contratos de consulta estão em [docs/openapi](openapi/README.md).

## Testes locais isolados

O laboratório abaixo usa **cliente e Traefik reais, com APIs simuladas** a partir dos exemplos OpenAPI. Não contém banco, credenciais ou volumes da aplicação. A porta é **39085**, restrita ao loopback. Ele não valida PostgreSQL, RabbitMQ ou o Ingress Kubernetes.

```sh
docker compose --env-file /dev/null -p aps-app05-validacao -f tests/cliente/compose.test.yaml up --build -d --wait --wait-timeout 120
npm run test:cliente
npm run test:cliente:e2e
```

Abra **http://127.0.0.1:39085/** para ver a prévia com dados sintéticos. `--env-file /dev/null` evita carregar o `.env` real no macOS/Linux; em PowerShell/Windows forneça um arquivo de ambiente vazio dedicado ao laboratório. O comando de navegador usa Chrome headless com perfil temporário de automação. Com outro Chromium instalado, forneça `PLAYWRIGHT_CHROMIUM_EXECUTABLE` com seu executável; ele não aponta para nem reutiliza um perfil pessoal.

Os testes cobrem as nove rotas na mesma origem, unidades, identificação de pod, sucesso/vazio, HTTP 500, JSON inválido, conexão, timeout, resposta atrasada, HTML como texto, limite visual e tela de 375 px. Resultados, rede e capturas ficam em `output/cliente/` e `output/cliente-playwright/`, ignorados pelo Git. As APIs simuladas possuem uma rota de controle exclusiva dos testes, ausente das APIs reais e da imagem do cliente.

Para encerrar **somente esse laboratório**:

```sh
docker compose --env-file /dev/null -p aps-app05-validacao -f tests/cliente/compose.test.yaml down
```

O projeto Compose e sua rede são exclusivos. Esse encerramento não remove dados ou volumes do ambiente da aplicação.
