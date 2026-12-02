# Contratos HTTP e evento de alertas

As especificações OpenAPI **3.0.3** descrevem as operações existentes das três APIs e do HTTP interno do worker. São arquivos JSON autocontidos, com schemas, exemplos e referências locais, próprios para versionamento e importação em ferramentas. A APP-04 não adiciona rotas às APIs nem muda suas regras.

| Arquivo | Operações | Acesso |
| --- | --- | --- |
| [alagamento.openapi.json](alagamento.openapi.json) | Saúde, sensores, leituras e alertas de alagamento | Ingress `/alagamento` ou API direta na porta 3001 |
| [qualidade-ar.openapi.json](qualidade-ar.openapi.json) | Saúde, sensores, leituras, alertas e médias por estação | Ingress `/qualidade-ar` ou API direta na porta 3002 |
| [transito.openapi.json](transito.openapi.json) | Saúde, sensores, leituras e alertas de trânsito | Ingress `/transito` ou API direta na porta 3003 |
| [worker-alertas.openapi.json](worker-alertas.openapi.json) | Saúde e `GET /interno/alertas/{dominio}` | Service `worker-alertas:3004`, sem caminho no Ingress |
| [evento-alerta-v1.schema.json](evento-alerta-v1.schema.json) | Corpo da mensagem RabbitMQ v1, em JSON Schema draft-07 | Fila `aps.alertas.v1`; não é uma rota HTTP |

## Abrir a documentação

Com as dependências de desenvolvimento instaladas (`npm ci`), execute na raiz:

```sh
npm run docs:validate
npm run docs:serve
```

Abra **http://127.0.0.1:3080** e selecione o contrato na barra superior. O Swagger UI e as especificações são servidos localmente, sem CDN nem envio para um validador externo. O visualizador não precisa de banco, cluster ou APIs em execução e não lê arquivos de ambiente. Para outra porta: `npm run docs:serve -- 3081`. Encerre com Ctrl+C.

Os controles de envio de requisições estão desabilitados. Para executar os exemplos, use Postman ou curl. Isso preserva a configuração atual de CORS das APIs. Este visualizador de contratos não substitui o cliente web da APP-05.

## Importar no Postman

1. Selecione **Import** e escolha um arquivo `*.openapi.json` desta pasta.
2. Gere uma collection a partir da especificação, quando a ferramenta oferecer essa opção. Repita para os três domínios conforme necessário.
3. Configure a URL base da collection conforme o servidor escolhido. Os contratos incluem o Ingress e a API direta. O nome da variável gerada pode variar conforme a versão da ferramenta.
4. Cadastre o sensor com `POST /send/sensor`; os exemplos cobrem os dez tipos. Copie o `id` da resposta para `sensorId` da leitura correspondente.
5. Envie a leitura e consulte sensores, leituras e alertas. Um POST 201 não significa que o alerta já foi processado.

IDs e datas dos exemplos são ilustrativos. Não pressuponha que os IDs 1, 2 ou 3 existam no banco. A especificação do worker serve às integrações internas; importar esse contrato não torna seu endereço acessível fora do cluster. Nenhuma collection existente é substituída pelos scripts deste projeto.

## URL direta e Ingress

O `servers.url` contém o prefixo do gateway. Os caminhos de `paths` são os mesmos registrados no Express. Exemplos equivalentes para alagamento:

```text
API direta: http://localhost:3001/get/alagamento
Ingress:    http://localhost:30080/alagamento/get/alagamento
```

O Traefik remove `/alagamento`, `/qualidade-ar` ou `/transito` antes de encaminhar à API. Não repetir o prefixo na URL base e no path. Ajuste host/porta para o laboratório utilizado. O servidor de documentação 3080 é independente do gateway e das APIs.

## Regras que os contratos preservam

- O cadastro exige nome e tipo; qualidade do ar também exige estação. Nome e estação passam por `trim`; nome duplicado retorna 409.
- Cada leitura exige `sensorId` inteiro positivo até 2147483647, timestamp ISO com fuso e exatamente uma medida reconhecida. A API consulta o cadastro para conferir se o tipo é compatível; essa existência não pode ser provada apenas pelo schema JSON.
- Timestamp usa `T`, segundos e fuso `Z` ou `±hh:mm`; fração opcional de um a três dígitos e calendário válido. A resposta preserva o instante em UTC; `createdAt` registra a gravação separadamente.
- As respostas de leitura incluem o objeto `sensor` e todas as medidas do domínio. As medidas não usadas são `null`. Na entrada, essas medidas devem ser omitidas, não enviadas como `null`.
- Números precisam ser finitos. A implementação não impõe faixas físicas; por isso os schemas não inventam limites mínimos/máximos para medidas. Ocupação usa convencionalmente a fração 0–1, mas a API aceita outros números finitos. GPS exige texto não vazio, sem interpretar coordenadas.
- Os corpos aceitam campos extras desconhecidos, ignorados pela aplicação. Em qualidade do ar, `estacao` e `no3` são explicitamente rejeitados nas leituras; estação pertence ao cadastro e o poluente é `no2`.
- GETs de sensores, histórico e alertas não oferecem filtros nem paginação; parâmetros adicionais são ignorados. Sensores e leituras não têm ordem garantida. Alertas são ordenados por timestamp e ID decrescentes.
- A consulta `/get/qualidade-ar/media-estacoes` aceita apenas `de` e `ate`, cada um uma vez. Repetições, arrays, chaves desconhecidas e intervalos inválidos retornam 400. Usa `[de, ate)`; sem `ate`, usa agora; sem `de`, usa 24 h antes de `ate`. A resposta contém período, unidade e `estacoes`; sem dados, `estacoes: []`.
- Não há autenticação de aplicação nesta versão. As URLs e os exemplos não contêm credenciais.

| Tipo | Medida | Unidade |
| --- | --- | --- |
| NIVEL_CORREGO | nivelCorregoCm | cm relativos à referência fixa do ponto |
| PLUVIOMETRO | chuvaAcumuladaMm | mm nos últimos 60 minutos |
| NIVEL_VIA | nivelAguaViaCm | cm relativos à referência fixa do ponto |
| MP25 | mp25 | PM2.5 em µg/m³ |
| CO | co | ppm |
| NO2 | no2 | µg/m³ |
| TEMPERATURA | temperatura | °C |
| RADAR | velocidade | km/h |
| GPS | posicao | texto; exemplos latitude,longitude em graus decimais |
| OCUPACAO | ocupacao | fração; 0.80 representa 80% |

## Respostas, saúde e identificação

Os controllers retornam `{ "error": "mensagem" }` para erros tratados. As mensagens e os status estão exemplificados por operação: 400 para entrada/timestamp/medida inválida, 404 para sensor inexistente, 409 para nome duplicado e 500 para falha inesperada. Cadastro e leitura retornam 201, não 200.

O parser JSON do Express pode responder **HTML** para JSON malformado ou valor primitivo rejeitado (400) e corpo acima do limite padrão de 100 kb (413). Esses casos estão declarados separadamente; não se presume que todo erro do servidor seja JSON. Caminho inexistente pode retornar HTML 404 do Express e não é uma operação de domínio.

`/health/live` responde 200 com `status: ok`, sem consultar dependências. `/health/ready` responde 200 `ready` ou 503 `unavailable`. Nas APIs consulta o banco próprio; no worker consulta banco e conexão do consumidor RabbitMQ. Cache e HTTP do worker não participam da prontidão das APIs.

`X-Pod` identifica a instância (`POD_NAME` ou hostname). `X-Versao` informa `APP_VERSION` ou `nao-informada`. No GET público de alertas, os headers identificam a API que respondeu, não o worker consultado por ela.

## HTTP de alertas e contrato RabbitMQ

Cada API grava leitura/tarefa no seu schema e publica eventos de seu próprio domínio. O worker apenas consome e persiste alertas em `alertas`. O GET público `/get/alertas` consulta o endpoint interno com domínio fixo, timeout de 3 s e validação do JSON; falha retorna o 500 existente. Detalhes do isolamento e da migração estão em [isolamento-dados.md](../isolamento-dados.md).

O evento v1 contém `versao`, `dominio`, `leituraId`, `sensorId`, `valor` e `timestamp`. O JSON Schema inclui um exemplo para cada domínio e permite campos extras, assim como o consumidor atual. A versão precisa ser o número 1. Não há senha nem URL de banco no evento.

| Domínio | Sensor que gera tarefa | Valor | Regra padrão demonstrativa |
| --- | --- | --- | --- |
| ALAGAMENTO | NIVEL_CORREGO | cm | Maior que 150; `ALERTA_NIVEL_CORREGO_CM` |
| QUALIDADE_AR | MP25 | µg/m³ | Maior que 35; `ALERTA_MP25` |
| TRANSITO | OCUPACAO | fração | Maior que 0.80; `ALERTA_OCUPACAO` |

Esses tipos criam tarefa para toda leitura válida, inclusive abaixo do limite. O worker usa o limite vigente no momento do processamento; igualdade não gera alerta. Os demais tipos não geram tarefa. Os valores são ilustrativos para demonstração, não limites regulatórios.

A fila `aps.alertas.v1` é durável, com mensagens persistentes, `contentType: application/json`, `messageId: dominio:leituraId`, publicação mandatory e confirmação do broker. O consumidor declara a fila e `aps.alertas.invalidos.v1`, usa `prefetch=1`, confirma após processamento/persistência e reencaminha inválidos à fila de inválidos. Falha transitória de processamento aguarda um segundo e permite reentrega.

O publicador remove a tarefa local somente após confirmação e com o token da reserva. Mensagens podem ser duplicadas; `messageId` não faz deduplicação automática. A unicidade `(dominio, leituraId)` no banco de alertas sustenta a idempotência. Um POST com falha de conexão/timeout pode ter sido gravado: não há repetição automática nem chave de idempotência de leitura.

## Validar e testar

```sh
npm run docs:validate
npm run test:openapi
npm test
```

`docs:validate` funciona sem build, banco ou rede: valida OpenAPI com Swagger Parser, compila schemas e confere exemplos com Ajv/ajv-formats. Requisições externas por `$ref` estão desabilitadas. As especificações JSON são os artefatos mantidos; não há geração automática a partir dos tipos TypeScript.

`test:openapi` executa build/tipos, validação dos arquivos e testes. Sem `TEST_ADMIN_DATABASE_URL`, a integração PostgreSQL é ignorada explicitamente; os testes de schema e HTTP com falhas simuladas continuam. Com essa variável apontando para instância **exclusiva de testes**, a fixture cria/remove banco descartável, aplica migrations e testa todos os dez tipos com usuários de runtime restritos.

Os testes confrontam os schemas com validações da aplicação, inventário de rotas, respostas HTTP/headers, erros, nulls, aggregate e HTTP do worker. O teste de contrato PostgreSQL não consome RabbitMQ: a regra/persistência é acionada diretamente para verificar o HTTP de consulta. A integração de transporte continua em `test:alertas`, com broker de testes próprio.

Ao mudar uma rota, campo, erro ou regra, atualizar implementação, especificação, exemplos e testes na mesma alteração. Um schema válido não comprova implantação no cluster, capacidade de carga ou integração AMQP.

Referências: [OpenAPI 3.0.3](https://spec.openapis.org/oas/v3.0.3.html), [Swagger Parser](https://github.com/APIDevTools/swagger-parser), [Ajv](https://ajv.js.org/) e [Swagger UI](https://github.com/swagger-api/swagger-ui).
