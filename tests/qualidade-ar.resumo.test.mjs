import assert from 'node:assert/strict'
import { once } from 'node:events'
import { test } from 'node:test'
import { createLeiturasService } from '../dist/api-qualidade-do-ar/services/leituras.service.js'
import { createLeiturasRepository } from '../dist/api-qualidade-do-ar/repositories/leituras.repository.js'
import { createApp } from '../dist/api-qualidade-do-ar/app.js'

test('media por estacao: ultimas 24h e intervalo [de, ate), com datas internas', async () => {
  const chamadas = []
  const estacoes = [{ estacao: 'Centro', quantidade: 2, mediaMp25: 20 }]
  const service = createLeiturasService({ mediasPorEstacao: async (...args) => { chamadas.push(args); return estacoes } }, {}, () => new Date('2026-11-13T12:00:00Z'))
  const resultado = await service.mediasPorEstacao({})
  assert.deepEqual(chamadas[0], [new Date('2026-11-12T12:00:00Z'), new Date('2026-11-13T12:00:00Z')])
  assert.equal(resultado.estacoes, estacoes)
  await service.mediasPorEstacao({ ate: '2026-11-13T09:00:00-03:00' })
  assert.deepEqual(chamadas[1], chamadas[0])
  await service.mediasPorEstacao({ de: '2026-11-13T11:00:00Z' })
  assert.deepEqual(chamadas[2], [new Date('2026-11-13T11:00:00Z'), new Date('2026-11-13T12:00:00Z')])
})

test('media por estacao: datas invalidas e intervalo invertido nao consultam o banco', async () => {
  let consultas = 0
  const service = createLeiturasService({ mediasPorEstacao: async () => { consultas++; return [] } }, {})
  for (const query of [{de:'2026-02-30T10:00:00Z'}, {de:'2026-11-13T10:00:00'}, {ate:'invalido'},
    {de:'2026-11-13T12:00:00Z',ate:'2026-11-13T11:00:00Z'}, {de:'2026-11-13T12:00:00Z',ate:'2026-11-13T12:00:00Z'}]) {
    await assert.rejects(service.mediasPorEstacao(query), e => e.codigo === 'PERIODO_INVALIDO')
  }
  assert.equal(consultas, 0)
})

test('repository: agrega no PostgreSQL e parametriza datas, sem carregar o historico', async () => {
  const chamadas = []
  const repository = createLeiturasRepository({ $queryRaw: async (sql, ...valores) => { chamadas.push({sql:sql.join('?'),valores});return [] } })
  const de = new Date('2026-11-12T12:00:00Z'), ate = new Date('2026-11-13T12:00:00Z')
  assert.deepEqual(await repository.mediasPorEstacao(de,ate), [])
  assert.deepEqual(chamadas[0].valores,[de,ate])
  assert.match(chamadas[0].sql,/AVG\(l\."mp25"\)/)
  assert.match(chamadas[0].sql,/COUNT\(\*\)::int/)
  assert.match(chamadas[0].sql,/GROUP BY s\."estacao"/)
  assert.match(chamadas[0].sql,/IS NOT NULL/)
  assert.match(chamadas[0].sql,/>= \? AND l\."timestamp" < \?/)
})

test('rota de medias: JSON, ausencia de resultados, query invalida, falha e X-Pod', async t => {
  let falhar = false, consultas = 0
  const prisma = { $queryRaw: async () => { consultas++; if(falhar) throw new Error('falha simulada'); return [] } }
  const server = createApp(prisma).listen(0,'127.0.0.1');await once(server,'listening')
  t.after(() => new Promise(resolve => { server.close(resolve);server.closeAllConnections() }))
  const url = `http://127.0.0.1:${server.address().port}/get/qualidade-ar/media-estacoes`
  let r=await fetch(url+'?de=2026-11-12T12:00:00Z&ate=2026-11-13T12:00:00Z')
  assert.equal(r.status,200);assert.ok(r.headers.get('x-pod'))
  assert.deepEqual(await r.json(), {de:'2026-11-12T12:00:00.000Z',ate:'2026-11-13T12:00:00.000Z',unidade:'µg/m³',estacoes:[]})
  for(const query of ['?de=x&de=y','?de[]=x','?sensorId=1','?de=sem-fuso','?ate=2026-02-30T12:00:00Z']) {
    r=await fetch(url+query);assert.equal(r.status,400);await r.text()
  }
  assert.equal(consultas,1)
  t.mock.method(console,'error',()=>{});falhar=true
  r=await fetch(url);assert.equal(r.status,500)
  assert.deepEqual(await r.json(),{error:'erro ao consultar as medias por estacao'})
})
