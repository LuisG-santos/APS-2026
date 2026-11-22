# Média de PM2.5 por estação

Rota interna: `GET /get/qualidade-ar/media-estacoes`.

Pelo Ingress: `http://localhost:30080/qualidade-ar/get/qualidade-ar/media-estacoes`.

Essa consulta atende ao exemplo de agregação da ficha: reúne as leituras de PM2.5 de sensores da mesma estação e retorna média e quantidade. Por exemplo, dois sensores da estação Centro enviando 10 e 30 µg/m³ produzem média 20 e quantidade 2. CO, NO₂ e temperatura não entram nessa conta.

## Período e resposta

`de` e `ate` são opcionais e exigem ISO com fuso. Sem parâmetros, o período são as últimas 24 horas. Com apenas `ate`, calcula as 24 horas anteriores a esse limite; com apenas `de`, consulta até agora. O início é inclusivo e o fim é exclusivo.

~~~sh
curl 'http://localhost:30080/qualidade-ar/get/qualidade-ar/media-estacoes?de=2026-11-12T12:00:00Z&ate=2026-11-13T12:00:00Z'
~~~

Exemplo ilustrativo:

~~~json
{
  "de": "2026-11-12T12:00:00.000Z",
  "ate": "2026-11-13T12:00:00.000Z",
  "unidade": "µg/m³",
  "estacoes": [
    { "estacao": "Centro", "quantidade": 2, "mediaMp25": 20 }
  ]
}
~~~

Sem leituras correspondentes, `estacoes` é `[]`. Média zero é um resultado válido. Datas inválidas, intervalo vazio/invertido, parâmetros repetidos e parâmetros desconhecidos retornam 400; falha inesperada no banco retorna 500.

## Como o código funciona

1. `app.ts` registra a rota no controller de leituras.
2. O controller valida o formato da query com `contracts.ts`.
3. O service valida as datas e determina o período.
4. O repository executa um único SELECT com JOIN, GROUP BY, AVG e COUNT no PostgreSQL. O Prisma parametriza as datas; a aplicação não carrega todas as leituras para calcular a média em memória.
5. O controller serializa o período em UTC e retorna o JSON.

O schema foi preservado: a estação pertence a `SensorQualidadeAr`, enquanto valor e timestamp pertencem à leitura. Essa rota consulta diretamente o PostgreSQL, sem cache. O Redis continua atendendo `GET /get/sensores`.

## Medição de carga

No teste de GET agregado, fixe `de` e `ate` uma única vez e mantenha o mesmo conjunto de leituras nas três repetições. Cadastros adicionais sem leituras não alteram esse resultado. Assim é possível observar o custo da agregação no banco sem misturar ingestão simultânea ou uma consulta de histórico que cresce a cada requisição.

~~~sh
python scripts/desempenho/carga.py --api qualidade-ar --metodo GET --perfil base --degraus 1,2,4,8 --rota '/qualidade-ar/get/qualidade-ar/media-estacoes?de=2026-11-12T12:00:00Z&ate=2026-11-13T12:00:00Z'
~~~

Substitua as datas por um período real com dados. A base exige uma réplica por API, HPA removido e estabilização antes de cada rodada; veja [o procedimento de desempenho](desempenho.md).

## Verificação

Os testes de service e HTTP verificam período, formato, serialização, respostas vazias e erros. O teste de integração usa `TEST_DATABASE_URL` para conferir no PostgreSQL sensores diferentes da mesma estação, média zero, exclusão de CO e fim exclusivo. Ele cria e remove apenas seus próprios registros no banco de teste.
