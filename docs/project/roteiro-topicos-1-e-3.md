# Roteiro dos tópicos 1 e 3

Este roteiro segue os tópicos **1 A aplicação em uma explicação curta** e **3 Docker e o ambiente de execução** do documento enviado. O tópico 2 é a distribuição de tempo, não precisa ser apresentado como conteúdo.

Reserve aproximadamente **4 a 5 minutos**, incluindo as trocas de tela. Leia somente os trechos em citação. As instruções indicam o aplicativo, o arquivo e o que apontar. Ensaie antes com os resultados preparados.

## Antes de gravar

Deixe abertos:

| Aplicativo | O que preparar |
| --- | --- |
| VS Code | `docs/project/api.md`, `api-alagamento-inundacao/Dockerfile` e `docker-compose.yml`. |
| Postman | Um GET já preparado para `http://localhost:30080/alagamento/get/alagamento`, usando o Kubernetes. |
| Docker Desktop | Tela **Images**, com as imagens locais do projeto localizadas. |
| Terminal | Na raiz do projeto, como alternativa à tela de imagens do Docker Desktop. |

Confira antes que o Docker Desktop está funcionando, que as imagens estão disponíveis e que o GET responde. Na tela Images, procure `aps-alagamento`, `aps-qualidade-ar` e `aps-transito`; as imagens construídas pelo script Kubernetes usam a tag `etapa3-v5`.

Você pode conferir pelo terminal, sem alterar o ambiente:

```sh
docker image ls --filter 'reference=aps-*'
```

Se não houver imagens, prepare o build antes da gravação. O script `scripts/k8s/build-imagens.ps1` é o usado no projeto para construir as cinco imagens do Kubernetes. Não é necessário executar builds ou iniciar o Compose durante esta fala.

Feche as abas dos arquivos de ambiente reais e dos Secrets locais. No Docker Desktop, mostre a lista de imagens; evite telas de inspeção de variáveis de ambiente que possam revelar credenciais.

## 0min00 a 1min05 Apresentação da aplicação

**Abra o VS Code em `docs/project/api.md`, na tabela das três APIs.** Comece com uma visão geral, sem abrir vários arquivos de código:

> “Nosso projeto recebe e consulta dados de sensores urbanos. Temos três APIs: alagamento e inundação, qualidade do ar e trânsito e transporte.
>
> Cada uma recebe um tipo de informação, como nível da água, concentração de poluentes ou ocupação. Primeiro cadastramos o sensor e depois enviamos suas leituras.”

**Ainda no mesmo documento, aponte as tecnologias e, rapidamente, as pastas no explorador do projeto:**

> “As APIs usam Node.js, TypeScript e Express. Os dados ficam em um PostgreSQL compartilhado, acessado com Prisma, que é o ORM. Internamente, separamos a entrada HTTP, as regras e o acesso ao banco em controller, service e repository.”

**Passe ao Postman.** Mostre o método GET, a URL preparada e envie a requisição:

```http
GET http://localhost:30080/alagamento/get/alagamento
```

**Aponte o status e o JSON retornado. Se houver registros, destaque um sensor e sua medida:**

> “Aqui consultamos as leituras salvas. O envio pode ser simulado pelo Postman ou por scripts Python. Essa é a aplicação que executamos na infraestrutura do projeto.”

**Para se preparar:** o GET não precisa de body. A URL acima usa o gateway Kubernetes. Se responder `200` com `[]`, a consulta retornou uma lista vazia; não afirme que há leituras salvas nessa saída. Se quiser mostrar um registro, prepare os dados antes do vídeo.

## 1min05 a 1min45 Imagem e container

**Abra o Docker Desktop na tela Images.** Aponte o nome de uma imagem do projeto e sua tag. Não clique em Run para iniciar outro ambiente durante a gravação.

> “Para executar esses processos com o ambiente preparado, usamos imagens Docker.
>
> A imagem reúne a aplicação, suas dependências e as instruções de execução. Aqui vemos as imagens do projeto e suas tags, que identificam as versões escolhidas.
>
> Container é uma instância em execução de uma imagem. Por exemplo, a mesma imagem da API pode iniciar mais de um container. A imagem é o pacote; o container é o processo executando a partir dele.”

**Alternativa se for mais fácil mostrar no terminal:** execute `docker image ls --filter 'reference=aps-*'` e aponte `REPOSITORY` e `TAG`. Use essa alternativa no lugar do Docker Desktop, sem repetir a fala.

**Para entender:** uma linha em Images não comprova que a API está rodando. A tela Containers mostra containers visíveis ao Docker Engine selecionado; a visão dos workloads Kubernetes depende da configuração do Docker Desktop e do runtime. Para mostrar pods na parte de Kubernetes, use `kubectl`, sem depender de eles aparecerem nessa lista.

## 1min45 a 2min55 Dockerfile e construção em estágios

**Volte ao VS Code e abra `api-alagamento-inundacao/Dockerfile`.** Use somente este como exemplo; os outros dois seguem o mesmo padrão.

**1. Aponte `FROM node:22-bookworm-slim AS build`, os `COPY` e `RUN npm ci`:**

> “Este Dockerfile descreve como construir a imagem. Começamos de uma base com Node.js 22. Copiamos os arquivos necessários e instalamos as dependências. A construção também gera o Prisma Client e compila o TypeScript.”

**2. Desça até `FROM ... AS runtime` e os `COPY --from`:**

> “Usamos construção em estágios. A etapa de build prepara o código; a de runtime recebe os arquivos compilados e as dependências de execução. Assim, separamos o que serve para construir do que precisa estar na imagem que vai executar a API.”

**3. Aponte `USER node`, `EXPOSE 3001` e o `CMD` da API, antes do target worker:**

> “Aqui executamos sem o usuário root. EXPOSE informa a porta prevista, mas não publica o acesso sozinho. O CMD define o processo iniciado pelo container: neste caso, a API de alagamento.”

**Para entender:** `RUN` executa uma etapa durante a construção; `CMD` define o comando padrão da execução do container. `migrate` mantém ferramentas de migrations, e o target `worker` inicia o processamento de alertas. Não precisa detalhar esses targets nesta fala. A URL fictícia no build serve à geração do Prisma Client; não aplica migrations no banco real.

## 2min55 a 3min45 Compose rede e armazenamento

**Abra `docker-compose.yml`.** Aponte `services`, o banco `db`, uma API e as dependências de inicialização:

> “O Compose reúne a configuração de vários serviços em um arquivo. Aqui temos PostgreSQL, migrations e as três APIs.
>
> Na inicialização, as migrations aguardam o banco saudável, e as APIs aguardam a conclusão das migrations. Isso evita iniciar a aplicação antes da preparação do banco.”

**Aponte o nome `db`, a porta 5432 da conexão interna e o volume `aps-db-data`:**

> “Os serviços se encontram pelo nome na rede interna. A API usa db para encontrar o PostgreSQL, porque localhost dentro de um container aponta para o próprio container.
>
> O volume aps-db-data guarda os dados separadamente dos containers, permitindo preservá-los quando os containers são recriados.”

**Para entender:** os serviços de cliente com curl fazem verificações e podem terminar com código zero. O Compose atual não inicia Redis, RabbitMQ nem worker; o conjunto completo está nos manifestos Kubernetes. Mostre esses blocos como configuração, sem afirmar que o Compose está rodando se você estiver usando apenas Kubernetes.

## 3min45 a 4min10 Ligação com Kubernetes

**Mantenha o VS Code aberto e aponte a pasta `k8s` no explorador, sem explicar os manifestos ainda:**

> “O Docker fornece o pacote de execução. Na etapa seguinte, o Kubernetes administra as instâncias desses processos, sua comunicação, recuperação e escala.
>
> No nosso projeto, o ambiente completo inclui também cache Redis, fila RabbitMQ e worker de alertas. As configurações dessa execução estão na pasta k8s, que será apresentada a seguir.”

Se outro integrante assumir o próximo tópico, faça a passagem após essa frase. Se você continuar, abra o manifesto correspondente ao assunto seguinte.

## Resumo do que mostrar

1. **VS Code, guia das APIs:** três domínios e tecnologias, com visão rápida das camadas.
2. **Postman:** GET de leituras, status e resposta JSON.
3. **Docker Desktop, Images:** nome e tag de uma imagem; diferença entre imagem e container.
4. **Dockerfile:** base, construção, runtime e comando da API.
5. **Compose:** serviços, dependências, comunicação por nome e volume.
6. **Pasta k8s:** transição para a orquestração.

O foco é o papel de cada tecnologia. Instalar programas, acompanhar um build completo e demonstrar cadastro de todos os sensores podem ficar fora desta parte curta.

## Conceitos para responder perguntas

- **Imagem não é container:** uma é o pacote; o outro é sua execução. Tags podem ser alteradas, portanto não equivalem a um identificador imutável do conteúdo.
- **Container não é uma máquina virtual completa:** processos em containers compartilham o kernel do ambiente hospedeiro. No Docker Desktop do macOS, containers Linux executam em um ambiente Linux virtualizado.
- **Geração não é migration:** gerar o Prisma Client prepara código de acesso; migrations alteram a estrutura do banco.
- **Build não é execução:** construir a imagem não inicia automaticamente a API. `EXPOSE` também não publica uma porta sozinho.
- **Credenciais não entram na explicação visual:** `.dockerignore` exclui os arquivos de ambiente reais do contexto enviado ao build. Use apenas exemplos públicos e referências.
- **Compose e Kubernetes têm configurações próprias:** ambos usam imagens, mas Kubernetes não executa o arquivo Compose. O build e a disponibilidade das imagens precisam ser preparados para o ambiente escolhido.

Referências: [imagem e container](https://docs.docker.com/get-started/docker-concepts/the-basics/what-is-a-container/), [build em estágios](https://docs.docker.com/build/building/multi-stage/), [rede no Compose](https://docs.docker.com/compose/how-tos/networking/) e [ordem de inicialização](https://docs.docker.com/compose/how-tos/startup-order/).
