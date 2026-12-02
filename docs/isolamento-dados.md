# Isolamento de dados por serviço

A aplicação usa um PostgreSQL e um banco `aps`, com quatro schemas e usuários de runtime. A mudança APP-03 está no código; o banco existente não é migrado por atualizar o repositório ou gerar os clients.

| Processo | Schema | Usuário | Dados |
| --- | --- | --- | --- |
| Alagamento | alagamento | aps_alagamento | Sensores, leituras e TarefaAlerta local |
| Qualidade do ar | qualidade_ar | aps_qualidade_ar | Sensores, leituras e TarefaAlerta local |
| Trânsito | transito | aps_transito | Sensores, leituras e TarefaAlerta local |
| Worker/consulta de alertas | alertas | aps_alertas | Alerta |

Cada processo importa seu client gerado. Usuários de runtime não são proprietários dos objetos e não recebem DDL nem acesso às tabelas de outro serviço. Um único banco continua sendo um ponto de falha; isolamento lógico não significa alta disponibilidade.

## Fluxo

1. API grava leitura e tarefa na mesma transação, para os três tipos com regra.
2. O publicador da própria API reserva uma tarefa com token e prazo de 15 s, usando o relógio do banco. Uma operação SQL curta com `SKIP LOCKED` evita disputa entre réplicas.
3. A transação termina antes da chamada AMQP. Após confirmação do broker, a API remove a tarefa somente se ainda possuir o token. Falha libera a reserva; morte do processo permite retomada após o prazo.
4. O worker consome `aps.alertas.v1`, compara o limite e salva Alerta antes de confirmar consumo. Unicidade por domínio/leitura impede alertas duplicados.
5. `GET /get/alertas` continua público na API do domínio. Ela consulta `GET /interno/alertas/:dominio` no worker com domínio fixo, timeout de 3 s e validação da resposta. Não há fallback para SQL do worker.

Não há garantia de publicação exatamente uma vez: confirmação perdida, falha após publicar ou reserva expirada podem causar reentrega. O consumidor deve permanecer idempotente. A fila de inválidos e o evento v1 são preservados.

Broker/worker indisponível não impede POST 201 se a transação local foi concluída. Readiness da API consulta seu banco; a do worker consulta seu banco e broker. A consulta de alertas depende da disponibilidade HTTP do worker e devolve o 500 já existente em caso de falha. Não transforma erro em lista vazia.

## Clients e migrations

- `prisma/alagamento/`, `prisma/qualidade-ar/`, `prisma/transito/`, `prisma/alertas/`: modelos e histórico próprios.
- `prisma/schema.prisma` e `prisma/migrations/`: legado preservado; o client global é usado apenas pela administração e pelos testes históricos, não pelas APIs/worker.
- `generated/prisma/`: clients locais ignorados pelo Git; build copia os clients para `dist/generated/prisma/`.
- `scripts/prisma.mjs`: executa Prisma em diretório temporário, sem procurar `.env` real. Generate/validate usam URL fictícia; migrations exigem URLs administrativas explícitas.

```sh
npm run db:generate
npm run db:validate
npm run build
npm run typecheck
```

Migrations usam `aps_migracao`, não usuários de runtime. O provisionador cria os schemas; migrations não recebem CREATE no banco inteiro. Cada implantação de migration reaplica grants explícitos, incluindo somente SELECT no histórico `_prisma_migrations`. Tabelas futuras ficam fechadas até essa etapa.

## Configuração

Consulte somente os arquivos de exemplo para preparar a configuração. Não substitua a senha administrativa de um volume existente por uma senha nova de exemplo.

No host, cada API seleciona `ALAGAMENTO_DATABASE_URL`, `QUALIDADE_AR_DATABASE_URL` ou `TRANSITO_DATABASE_URL`. O worker seleciona `ALERTAS_DATABASE_URL`. Todos também aceitam `DATABASE_URL` específica do processo; o startup rejeita usuário/schema incompatíveis. Configure ainda `RABBITMQ_URL` e `ALERTAS_URL` nas APIs.

Administração exige variáveis na sessão, sem carregamento automático de arquivos:

- `ADMIN_DATABASE_URL`: administrador existente, apenas no provisionamento/cópia/retorno.
- `MIGRATION_DB_PASSWORD` e as quatro senhas de runtime: iguais às fornecidas ao gerar as URLs dos serviços.
- `MIGRATION_DATABASE_URL_ALAGAMENTO`, `MIGRATION_DATABASE_URL_QUALIDADE_AR`, `MIGRATION_DATABASE_URL_TRANSITO`, `MIGRATION_DATABASE_URL_ALERTAS`: usuário aps_migracao e schema correto.

Senhas com caracteres reservados devem ser codificadas na URL. O gerador de Secrets usa `URL` para essa codificação. O Compose recebe URLs completas em variáveis COMPOSE_* para não interpolar senhas sem codificação. O [Compose completo](docker-compose.md) inclui cliente, gateway, Redis, fila e worker. Seu job de preparação cria contas/schemas somente em banco vazio; em estrutura existente faz validação sem trocar senhas. A guarda de tabelas em public exige a migração manual e a conferência descritas abaixo antes da reutilização.

## Procedimento de instalação e migração

**Não execute a sequência em banco com dados sem janela de manutenção e backup restaurado em teste.** Os comandos abaixo são instruções operacionais; não foram aplicados ao cluster/banco do projeto durante o desenvolvimento da APP-03.

1. Construir e testar as imagens novas. Salvar configuração anterior, réplicas, HPA, imagens e referência dos volumes.
2. Para legado: interromper carga, impedir novos POSTs e encerrar APIs/publicadores e worker, controlando HPA. Registrar contagens, tarefas pendentes e estado das filas, sem purgar mensagens.
3. Fazer backup consistente do banco e das definições administrativas por ferramenta adequada, em armazenamento restrito fora do Git. Testar restauração. Não exibir dumps ou senhas.
4. Fornecer as variáveis administrativas/senhas pela sessão e provisionar roles/schemas:

```sh
npm run db:provisionar -- --manutencao-confirmada
npm run db:migrate
```

O provisionador rejeita papéis existentes privilegiados/herdados ou usuários de runtime que sejam donos de objetos. Também fecha CREATE em public. Rever usos fora do projeto antes de executar em banco compartilhado com outras aplicações. As migrations exigem schemas previamente provisionados.

5. **Banco novo:** não há cópia de legado. **Banco anterior:** copiar os registros e conferir antes de iniciar qualquer processo novo:

```sh
npm run db:copiar-legado -- --manutencao-confirmada --backup-validado
npm run db:conferir-legado
```

A cópia recusa destinos com dados. Preserva IDs públicos, datas, valores/NULLs, estação e associações; particiona tarefas por domínio e ajusta sequences de destino, respeitando inclusive posições já consumidas na origem sem registro correspondente. Origem permanece intacta. Não altera histórico de migrations antigo.

6. Preparar as conexões de runtime, iniciar worker e APIs e validar POST/GET, reentregas e saúde. A ativação do processamento encerra a possibilidade de rollback simples, mesmo antes de reabrir os POSTs públicos.
7. Reabrir tráfego e restaurar políticas de escala após aceite. Não excluir legado, volumes ou backup nesta fase.

### Kubernetes

As imagens de APIs/worker/migrador usam `app06-v1`, alinhadas ao Compose validado. Os manifestos apontam para os quatro Secrets de runtime e para `aps-db-migracao`; o banco mantém a credencial administrativa original. O Job é `aps-migrate-app06-v1`. Os init containers verificam o histórico de migration do próprio serviço.

Com as senhas novas já definidas na sessão, o gerador abaixo cria somente os cinco Secrets novos, com permissão de arquivo 600. Não lê `.env`/Secrets existentes e recusa sobrescrita:

```sh
node scripts/k8s/gerar-secret-isolamento.mjs
```

O gerador padrão usa `banco:5432/aps`; confirme o banco e o host antes da operação. Ele **não cria usuários no PostgreSQL**: os valores precisam corresponder ao provisionamento. RabbitMQ continua com seu Secret separado. Neste passo, as APIs passam a receber também a conexão de publicação AMQP; o consumidor/worker continua exclusivo para os alertas.

Aplicar os manifestos somente dentro do procedimento de corte, após provisionamento, preparação das imagens e dos Secrets. Em banco legado, concluir a cópia antes de liberar Deployments/HPAs. O Job cria estruturas/aplica grants, mas não copia os dados antigos nem valida um backup por conta própria.

### Retorno

Antes de iniciar processos novos, os dados legados permanecem intactos; retomar configuração anterior seguindo a janela planejada. Depois da ativação, parar novamente todas as gravações/processamentos, fazer novo backup e reconciliar:

```sh
npm run db:reverter-legado -- --manutencao-confirmada --backup-validado
```

O retorno copia novos sensores/leituras/alertas sem sobrescrever conflitos divergentes. Tarefas usam `(dominio, leituraId)` e a sequência global do legado, pois IDs locais podem coincidir. Mensagens não são purgadas e podem ser reentregues. Verificar resultado e sequences antes de retomar a versão antiga. O procedimento é testado em fixtures; um backup operacional ainda precisa de ensaio próprio no ambiente que será migrado.

## Testes

```sh
npm test
npm run test:isolamento
npm run test:desempenho
```

Sem serviços de teste, integrações aparecem como ignoradas, nunca aprovadas implicitamente. Para SQL real, fornecer `TEST_ADMIN_DATABASE_URL` de **instância exclusiva de testes**: os testes criam e removem bancos aleatórios `aps_test_*`, provisionam papéis de teste e executam as migrations com o usuário aps_migracao. Não usam ADMIN_DATABASE_URL do projeto.

`TEST_DATABASE_URL` habilita testes históricos de migrations, com schemas temporários/transações. `TEST_RABBITMQ_URL`, junto de TEST_ADMIN_DATABASE_URL, habilita PostgreSQL + RabbitMQ; o broker/vhost precisa ser exclusivo, pois esse teste limpa suas filas. `TEST_REDIS_URL` habilita o Redis real. Não apontar essas variáveis para recursos do projeto ou da apresentação.

A suíte nova cobre cópia e retorno com dados anteriores, instalação vazia, sequences, privilégios negativos, histórico de migrations, grants para tabela futura, reserva concorrente/expirada, token antigo, atomicidade leitura/tarefa, dez tipos de sensor, consulta agregada, proxy HTTP, timeout, respostas inválidas e confirmações AMQP simuladas. Um teste com AMQP simulado não substitui a integração com RabbitMQ real.

As campanhas de novembro e seus scripts de preparação descrevem a arquitetura anterior. Atualizar o preparador/orquestrador e registrar novas imagens/commits na APP-08 antes de usá-los para medir esta versão. Não apresentar CSVs antigos como resultados da aplicação corrigida.
