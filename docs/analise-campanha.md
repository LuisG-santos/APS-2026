# Analisar a campanha corrigida — APP-09

Os scripts leem os CSVs/JSONs existentes e geram tabelas e gráficos. Não enviam carga, não acessam o Kubernetes e não alteram os arquivos brutos. A campanha real permanece na APP-10; o exemplo de validação desta etapa é **SIMULADO**.

A análise de campanha usa alagamento como referência, conforme o runner. `graficos.py` continua aceitando execuções isoladas com uma ou três APIs.

## Executar

Com o ambiente virtual de desempenho ativado:

```sh
# Confere registros, relógios e condições, sem gerar gráficos:
python scripts/desempenho/analisar_etapa5.py CAMINHO_DA_CAMPANHA --auditar

# Gera tabelas, painéis PNG e PDF consolidado em uma pasta nova:
python scripts/desempenho/analisar_etapa5.py CAMINHO_DA_CAMPANHA \
  --saida output/analise-campanha
```

Para incluir uma campanha que substituiu uma repetição inválida:

```sh
python scripts/desempenho/analisar_etapa5.py CAMPANHA_ORIGINAL \
  --incluir CAMPANHA_SUBSTITUTA --saida output/analise-com-substituicao
```

A original também deve estar presente: ela comprova que a tentativa substituída era inválida. O script não escolhe a execução com melhor desempenho, não conta a tentativa adicional como nova repetição e recusa duas tentativas válidas para o mesmo número.

`--p95-aceitavel-ms 50` declara o patamar da análise; use o critério definido antes do ensaio e registre eventuais mudanças. `--sem-figuras` permite conferir apenas tabelas/JSON. O destino precisa ser novo; para regenerar, escolha outra pasta. Assim, resultados anteriores e anotações não são sobrescritos.

## O que precisa coincidir

As campanhas combinadas precisam ter o mesmo protocolo, contexto e metadados de ambiente/código/recursos. A análise confere rotas, método, seed, etapas/duração, aquecimento, cadastro e imagens/IDs disponíveis. Uma imagem de mesmo nome com ID diferente é rejeitada.

Escala manual e cache exigem as mesmas condições de comparação. O número de réplicas é a variável da escala manual; não se muda simultaneamente carga ou limites. A linha de base, escala manual e cache também conferem as réplicas/HPA declarados no snapshot inicial. Dados insuficientes ou incompatíveis não são aprovados silenciosamente.

O aquecimento da comparação manual/cache passou a constar no protocolo como `aquecimento_comparacao`, configurável no runner por `--aquecimento-comparacao` (padrão 5 s). A base usa o aquecimento de cada degrau. Não é aplicado um descarte fixo inferido de outro ensaio. Campanhas anteriores sem essa declaração precisam de revisão do protocolo antes da coleta final.

Ao substituir uma repetição, o runner reutiliza o cadastro da preparação original e confere seus IDs pela API. Isso mantém o hash dos sensores para a comparação. As leituras POST continuam crescendo no banco; essa limitação permanece documentada.

## Arquivos gerados

| Arquivo | Uso |
|---|---|
| `README.md` | Tabelas legíveis, método, exclusões e limitações. |
| `repeticoes.csv` | Uma linha por condição/degrau de cada repetição; run ID, método/rota, duração, aquecimento, erros e CPU. |
| `sinteses.csv` | Mediana, mínimo/máximo e n disponível por métrica, mais percentis agrupados. |
| `janelas.csv` | Quantidade de sucessos/falhas, percentis e amostras pequenas por janela de 5 s. |
| `tempos.csv`, `linha-tempo.csv` | Eventos por repetição, decisão, prontidão e CPU relativa ao request. |
| `resumo-campanha.json` | Valores completos, protocolo, sínteses e estado da cobertura solicitada. |
| `manifesto-geracao.json` | Origens, run IDs e SHA256 dos arquivos usados. |
| `estado-geracao.json` | `concluido` ou `falhou`; conferir antes de utilizar resultados. |
| `relatorio-campanha.pdf` | Visões temporais e comparações consolidadas. |
| `rN-tN-<condicao>-<painel>.png` | Painéis separados, maiores e adequados à inclusão no relatório. |

Existem visões de latência, conclusões/s, erros, réplicas, HPA/versões e CPU absoluta. Os PNGs separados evitam reduzir seis painéis a uma imagem ilegível no Word. O PDF inclui visões completas e comparações. Cabeçalhos indicam condição, repetição/tentativa, run ID e falhas absolutas.

## Interpretar corretamente

- **P50/P95/P99 agrupados:** calculados diretamente nas latências das respostas válidas, com interpolação linear NumPy. A tabela distingue dados brutos de amostras da janela de comparação.
- **Mediana de P95 por execução:** mediana dos P95 de cada repetição. Não equivale ao P95 de todas as requisições reunidas, principalmente com tamanhos de amostra diferentes.
- **Faixa mínimo–máximo:** dispersão observada. Não é intervalo de confiança. O campo n informa quantas repetições têm aquela métrica disponível; ausência não vira zero.
- **Falhas:** aparecem como contagem e percentual. Uma falha rara não é arredondada para `0,00%`. Aquecimento e respostas que cruzam fronteiras podem ficar fora da comparação, mas seus erros continuam no total bruto e na coluna de exclusões.
- **Ganho:** `S(N)=OK/s(N)/OK/s(1)`, usando a referência da mesma repetição. Sem referência, o ganho fica ausente. O ideal N corresponde a fração serial zero no modelo de Amdahl; a fração ajustada não é medição do tempo do banco nem é forçada a [0,1].
- **CPU:** millicores medidos por container são diferentes da utilização percentual do request apresentada pelo HPA. Desired e ready são séries distintas; a decisão do HPA e a prontidão têm instantes e atraso próprios.
- **Recuperação:** se não houve degradação, o tempo de recuperação é não aplicável; eventual confirmação de estabilidade é separada. Se não houve observação suficiente, fica ausente. Zero não substitui dado desconhecido.
- **Idle:** uma janela sem novos envios e sem conclusões fica sem curva de vazão no gráfico; isso não representa queda da capacidade. Respostas tardias continuam contadas. O CSV preserva a contagem factual de conclusões.
- **Saturação:** candidatos da base são heurísticos para revisão. Não comprovam o gargalo; comparar CPU, erros, banco, gateway, fila e limitações do gerador/host compartilhado.

## Exportar evidências para revisão/versionamento

```sh
python scripts/desempenho/consolidar_etapa5.py \
  --campanhas CAMPANHA_ORIGINAL CAMPANHA_SUBSTITUTA \
  --saida evidencias/campanha-corrigida-ID
```

Pode informar somente uma campanha, se não houve substituição. O destino novo contém cópias permitidas das campanhas, incluindo tentativas excluídas/parciais, manifesto de publicação e `analise/`. Os arquivos são copiados sem reescrever os brutos e conferidos por SHA256. O conjunto continua analisável sem as pastas originais; os vínculos de substituição são resolvidos pelo manifesto. Arquivos privados, kubeconfig e `.env` não são copiados.

Confira e selecione o que será versionado conforme o `.gitignore` do projeto. O script não faz commit/push. Não misture simulação, dados históricos e coleta da revisão final. Campanhas antigas continuam com o modo histórico de análise; as opções atuais rejeitam combinação automática com elas.

## Validação desta etapa

```sh
npm run test:app09
npm run test:desempenho
```

Os testes usam dados conhecidos para percentis, janelas, falhas raras, múltiplas repetições, ganho pareado, substituição, incompatibilidades, CPU ausente, relógios e regeneração sem modificar brutos. Os exemplos renderizados são SIMULADOS e não demonstram capacidade ou escala do cluster.

Referências de implementação: [NumPy percentile](https://numpy.org/doc/stable/reference/generated/numpy.percentile.html), [PDF com Matplotlib](https://matplotlib.org/stable/gallery/misc/multipage_pdf.html). A descrição do protocolo está em [campanha corrigida](experimentos-corrigidos.md).
