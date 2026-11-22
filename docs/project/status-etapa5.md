# Etapa 5 - resultados e preenchimento

Atualizado em **14/11/2026**. Os cinco experimentos foram executados e as três medições pendentes foram repetidas com relógios consistentes. A entrega reúne somente cenários aprovados na auditoria, preservando os arquivos e a origem de cada execução.

- **[Ficha original preenchida em PDF](../../output/pdf/ficha-etapa5-preenchida.pdf)**.
- **[Relatório, tabelas e gráficos](../../evidencias/etapa5/etapa5-validada-20261114T172648Z/README.md)**.
- [Análise crítica e limitações](../../evidencias/etapa5/etapa5-validada-20261114T172648Z/analise-critica.md).
- [Procedimento para repetir os experimentos](../experimentos-etapa5.md).

## Principais resultados

| Experimento | Resultado observado |
| --- | --- |
| Escala 1/2/4/8 réplicas | 672,40 / 872,78 / 1117,11 / 1029,18 OK/s; mesma carga de oito trabalhadores por 60 s, descartando 5 s iniciais. |
| Ganho sobre uma réplica | 1,00x / 1,30x / 1,66x / 1,53x. Aumentar réplicas não deu ganho proporcional neste ensaio. |
| HPA | Chegou a dez réplicas prontas. Primeira decisão em 27,70 s; primeiros novos pods prontos em 34,29 s; redução observada em 374,58 s. |
| Pod apagado | 109.677 tentativas, zero falhas; substituto pronto em aproximadamente 5,49 s. |
| Nó drenado | 103.259 tentativas, zero falhas; substituto no outro worker em aproximadamente 6,23 s; nó descordonado. |
| Rolling update e undo | Zero falhas nos dois cenários; respostas das versões v0 e v1 demonstraram coexistência. |
| Comparação sem preStop | 16 falhas: 14 HTTP 502 e dois timeouts. Os ensaios ocorreram em datas diferentes e não houve repetição estatística. |
| Cache | Mesmos nove sensores, checksum igual, uma réplica e oito trabalhadores. Vazão medida: 127,45 → 231,16 OK/s; P95: 165,92 → 95,02 ms. |

A comparação manual usa a execução `manual-1` deste laboratório, não a Etapa 4, que tem outra topologia e outro banco. As medições selecionadas são de 13 e 14/11; crescimento do banco e variação do host não foram isolados. A fração serial estimada de Amdahl é um ajuste do modelo, não prova de que um componente específico consumiu toda essa parcela.

## O que acompanha a entrega

O laboratório kind tem um control-plane e dois workers em containers, no mesmo host/VM. O banco, fila, cache e gateway ficam no nó de apoio; o teste de drenagem não prova alta disponibilidade do banco ou do host. O cluster Docker Desktop original foi preservado.

A pasta `evidencias/etapa5/etapa5-validada-20261114T172648Z/` contém CSVs HTTP compactados sem perda, séries por segundo, resumos, comandos, métricas, eventos e PNGs. Os doze CSVs foram conferidos por SHA-256 após descompactação; `origens.json` registra também a auditoria de relógios de cada cenário. As tentativas rejeitadas permanecem locais e não fazem parte das tabelas finais.

Foram aprovados **55 testes Python**; os testes de associação entre evento HPA e amostra de réplicas/CPU também foram repetidos após o ajuste final. Ao terminar, laboratório e cluster original estavam com três APIs 2/2 e HPAs ativos. Os workers do laboratório estavam prontos e agendáveis.

## O que o grupo ainda precisa preencher/fazer

Os itens técnicos 1 a 10 da ficha possuem evidências. O **item 11 permanece marcado NÃO enquanto os novos arquivos não forem versionados**: revisar as alterações, fazer commit e enviar o material ao repositório. Não foi criado commit automaticamente.

Identificação, integrantes, assinaturas e visto/avaliação do professor ficaram em branco. A seção de verificação ao vivo contém os números do ensaio e indica que o professor precisa confirmar a demonstração.
