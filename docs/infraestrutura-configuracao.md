# Configuração, segredos e revisão da infraestrutura

A revisão APP-07 alinha os manifestos Kubernetes às imagens testadas no Compose: APIs, worker e migrador `app06-v1`; cliente `app05-v1`. Não aplica manifestos nem migra o banco existente. O procedimento de corte está em [isolamento de dados](isolamento-dados.md); as campanhas de novembro são históricas.

## Quem recebe cada credencial

| Secret Kubernetes | Conteúdo | Consumidor |
|---|---|---|
| `aps-db` | `POSTGRES_USER`, `POSTGRES_PASSWORD` | Somente o PostgreSQL |
| `aps-db-alagamento` | URL de `aps_alagamento`, schema `alagamento` | API e initContainer do domínio |
| `aps-db-qualidade-ar` | URL de `aps_qualidade_ar`, schema `qualidade_ar` | API e initContainer do domínio |
| `aps-db-transito` | URL de `aps_transito`, schema `transito` | API e initContainer do domínio |
| `aps-db-alertas` | URL de `aps_alertas`, schema `alertas` | Worker e seu initContainer |
| `aps-db-migracao` | Quatro URLs de `aps_migracao` | Job de migrations |
| `aps-fila` | Conta/senha padrão e URL AMQP | Broker; APIs/worker recebem só a URL via `secretKeyRef` |

O Job é `aps-migrate-app06-v1`. Seus initContainers de verificação usam a conta restrita de cada serviço, não a conta de migration. Cliente web e gateway não recebem conexão SQL. O ConfigMap mantém apenas configuração não secreta: portas, endereço Redis, HTTP interno do worker e limites ilustrativos de alerta.

PostgreSQL é uma instância compartilhada com quatro schemas/usuários, não quatro servidores. Cada API acessa seu domínio; o worker possui os alertas, consultados pelas APIs por HTTP. Os testes de isolamento verificam negação de acessos cruzados e de DDL no runtime.

## Exemplos e geradores

- [.env.k8s.example](../.env.k8s.example): estrutura da configuração, sem valores reais.
- [Secret administrativo](../scripts/k8s/secret.example.yaml), [conexões isoladas](../scripts/k8s/secret-isolamento.example.yaml) e [fila](../scripts/k8s/secret-fila.example.yaml): modelos com marcadores, fora de `k8s/` para evitar aplicação acidental.
- `gerar-secret.ps1`: lê o arquivo de ambiente indicado e gera somente o Secret administrativo. Aceita as novas variáveis do exemplo, mas não as inclui nesse Secret. Recusa sobrescrita sem `-Force`.
- `gerar-secret-isolamento.mjs`: usa somente variáveis da sessão e cria os cinco Secrets de conexões isoladas. Não lê `.env`, não cria contas no banco e não substitui arquivos existentes. Codifica caracteres reservados, inclusive `%`, preservando a senha literal. Em Unix grava com permissão 600.
- `gerar-secret-fila.mjs`: cria senha aleatória somente se o arquivo ainda não existir. Reutiliza o arquivo existente sem lê-lo ou trocá-lo.

Os geradores produzem arquivos locais; não aplicam Secrets no cluster. Senhas precisam corresponder às contas provisionadas. Alterar um arquivo ou Secret não troca a senha já gravada no PostgreSQL/RabbitMQ. Mantenha a credencial administrativa dos volumes existentes.

## Arquivos locais e histórico Git

As regras cobrem `.env` reais, `k8s/*.local.yaml`, `k8s/*.local.yml` e `.local/`. Exemplos públicos permanecem versionados. `.dockerignore` exclui arquivos privados do contexto de build.

O arquivo `k8s/02-fila-secret.local.yaml` foi retirado do índice com `git rm --cached`; seu conteúdo não foi aberto e o arquivo local foi preservado. A retirada fica preparada para o próximo commit do grupo. A regra de ignore sozinha não retiraria um arquivo já rastreado.

**O histórico anterior continua contendo esse caminho.** O responsável deve avaliar se os valores usados eram reais, quem teve acesso e se precisa rotacioná-los. Esta revisão não reescreve commits, revoga contas, substitui Secrets ou altera credenciais existentes. Em caso de rotação, coordenar conta do broker, URLs dos produtores/consumidor e reinicialização dos processos; somente editar o YAML não executa essas operações.

Para conferir apenas nomes, sem abrir valores:

```sh
git ls-files -- '.env' '.env.*' 'k8s/*.local.yaml' 'k8s/*.local.yml'
git check-ignore -- k8s/02-fila-secret.local.yaml
```

A primeira saída deve incluir apenas exemplos de ambiente, sem Secrets locais. Não imprimir Secrets ou a configuração Compose resolvida ao gerar evidências.

## O que foi conferido nos manifestos

| Item | Configuração |
|---|---|
| Versões | Tags fixas; build PowerShell e Compose coerentes com os YAMLs |
| Execução própria | Usuário node/UID 1000 nas seis imagens próprias; contextos não-root nos manifests |
| Recursos | Requests e limits de CPU/memória em containers, initContainers e Job |
| Saúde | `/health/live` verifica processo; `/health/ready` das APIs consulta o banco a cada chamada; worker depende também do consumidor RabbitMQ |
| Atualização | Deployments com RollingUpdate; APIs com `maxUnavailable: 0`, `maxSurge: 1` e preStop |
| Escala | HPA das três APIs de 2 a 10, alvo de CPU 60% do request de 100m |
| Métricas | metrics-server v0.9.0, Service/APIService/RBAC e probes próprios |
| Entrada | Ingress com `/`, `/alagamento`, `/qualidade-ar` e `/transito` |
| Persistência | StatefulSets de banco e fila com PVC `dados`, retenção em exclusão/escala e uma réplica |
| Identificação | `X-Pod` via hostname do pod; `X-Versao` compatível com a imagem da aplicação |

Um PVC preserva disco; não replica o banco nem protege sozinho contra perda do nó/disco. PostgreSQL e RabbitMQ continuam sendo instâncias únicas. Redis é cache reconstruível. O metrics-server tem `--kubelet-insecure-tls` por ser o manifesto de desenvolvimento local; isso não é uma configuração de produção.

## Executar a auditoria sem acessar o cluster

```sh
npm run infra:validate
npm run test:infra
```

A auditoria abre somente nomes `NN-nome.yaml` públicos em `k8s/`, excluindo os Secrets locais antes da leitura. Confere também nomes do índice Git, sem abrir conteúdo privado. Os testes geram arquivos sintéticos em diretórios temporários; PowerShell é necessário para testar o gerador administrativo. A suíte principal inclui esses testes.

Validação adicional de schemas, com [kubeconform](https://github.com/yannh/kubeconform) instalado:

```sh
kubeconform -strict -summary -kubernetes-version 1.34.0 \
  -ignore-filename-pattern '\.local\.ya?ml$' k8s/
```

A APP-07 verificou 41 recursos, todos válidos. Schemas e auditoria estática não comprovam que o cluster já foi atualizado nem que as métricas estão respondendo. Não são um `dry-run` do servidor Kubernetes.

## Verificação operacional depois do corte

Após provisionamento, backup/restore ensaiado, migração/conferência e disponibilização das imagens nos nós, seguir [o guia Kubernetes](kubernetes.md). Consultas de evidência no contexto de destino revisado, sem alterar o contexto global:

```sh
kubectl --context docker-desktop get pods,svc,ingress,hpa,pvc -n aps
kubectl --context docker-desktop get apiservice v1beta1.metrics.k8s.io
kubectl --context docker-desktop top pods -n aps
```

Essas verificações no cluster existente não foram executadas na APP-07. A atualização de Secrets e os testes de indisponibilidade exigem o procedimento operacional; não usar o script `scripts/k8s/testar.mjs` como auditoria somente leitura: ele exclui/recria pod do banco, altera escala e gera carga no contexto `docker-desktop`.

Referências: [HPA e CPU](https://kubernetes.io/docs/concepts/workloads/autoscaling/horizontal-pod-autoscale/), [remoção somente do índice Git](https://git-scm.com/docs/git-rm) e [codificação de URLs Node.js](https://nodejs.org/docs/latest-v22.x/api/url.html).
