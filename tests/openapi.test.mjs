import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { carregarContrato, carregarEvento, conferirExemplos, nomesContratos } from '../scripts/openapi/validar.mjs'
import { criarServidorDocs } from '../scripts/openapi/servir.mjs'
import { abrirHttp, conferirResposta, post } from './openapi.helpers.mjs'
import { createApp as alagamento } from '../dist/api-alagamento-inundacao/app.js'
import { createApp as qualidade } from '../dist/api-qualidade-do-ar/app.js'
import { createApp as transito } from '../dist/api-transito-e-transporte/app.js'
import { createWorkerApp } from '../dist/shared/alertas/app.js'
import { lerEvento } from '../dist/shared/alertas/alertas.service.js'
import { parseSensorTimestamp } from '../dist/shared/validation.js'
import * as alagamentoTipos from '../dist/api-alagamento-inundacao/contracts.js'
import * as qualidadeTipos from '../dist/api-qualidade-do-ar/contracts.js'
import * as transitoTipos from '../dist/api-transito-e-transporte/contracts.js'

const apis = [
  { nome: 'alagamento', app: alagamento, tipos: alagamentoTipos, sensor: 'isSensorAlagamentoBody', leitura: 'isAlagamentoBody', modelo: 'sensorAlagamento' },
  { nome: 'qualidade-ar', app: qualidade, tipos: qualidadeTipos, sensor: 'isSensorQualidadeArBody', leitura: 'isQualidadeArBody', modelo: 'sensorQualidadeAr' },
  { nome: 'transito', app: transito, tipos: transitoTipos, sensor: 'isSensorBody', leitura: 'isTransitoBody', modelo: 'sensorTransito' }
]

for (const nome of nomesContratos) {
  test(`OpenAPI ${nome}: especificação, exemplos e inventário de rotas`, async () => {
    const contrato = await carregarContrato(nome)
    assert.ok(conferirExemplos(contrato) > 0)
    const local = nome === 'worker-alertas' ? '../shared/alertas/app.ts' : `../${{ alagamento: 'api-alagamento-inundacao', 'qualidade-ar': 'api-qualidade-do-ar', transito: 'api-transito-e-transporte' }[nome]}/app.ts`
    const codigo = await readFile(new URL(local, import.meta.url), 'utf8')
    const reais = [...codigo.matchAll(/app\.(get|post)\('([^']+)'/g)].map(([, method, route]) => `${method} ${route.replace(/:([a-zA-Z]+)/g, '{$1}')}`).sort()
    const descritas = Object.entries(contrato.documento.paths).flatMap(([route, op]) => Object.keys(op).filter(m => ['get', 'post'].includes(m)).map(m => `${m} ${route}`)).sort()
    assert.deepEqual(descritas, reais)
    if (nome !== 'worker-alertas') {
      assert.equal(contrato.documento.servers[0].url, `http://localhost:30080/${nome}`)
      for (const route of ['/get/sensores', `/get/${nome}`, '/get/alertas']) {
        assert.equal(contrato.documento.paths[route].get.parameters, undefined, 'Não inventar filtros')
      }
    }
  })
}

for (const api of apis) {
  test(`OpenAPI ${api.nome}: tipos, medidas exclusivas, extras e timestamps compatíveis com runtime`, async () => {
    const c = await carregarContrato(api.nome)
    const sensorSchema = c.documento.components.schemas.SensorEntrada
    const leituraSchema = c.documento.components.schemas.LeituraEntrada
    const cadastro = c.documento.paths['/send/sensor'].post.requestBody.content['application/json'].examples
    const leituras = c.documento.paths[`/send/${api.nome}`].post.requestBody.content['application/json'].examples
    for (const [tipo, { value }] of Object.entries(cadastro)) {
      c.conferir(sensorSchema, value, tipo)
      assert.equal(api.tipos[api.sensor](value), true)
      const body = leituras[tipo].value
      c.conferir(leituraSchema, body, tipo)
      assert.equal(api.tipos[api.leitura](body), true)
      const campo = Object.keys(body).find(k => !['sensorId', 'timestamp'].includes(k))
      for (const invalido of [{ ...body, [campo]: null }, { sensorId: 1, timestamp: body.timestamp }, { ...body, sensorId: 2147483648 }]) {
        assert.equal(api.tipos[api.leitura](invalido), false)
        assert.throws(() => c.conferir(leituraSchema, invalido, tipo))
      }
      const outra = Object.values(leituras).map(e => e.value).find(e => !(campo in e))
      const misturada = { ...body, ...Object.fromEntries(Object.entries(outra).filter(([k]) => !['sensorId', 'timestamp'].includes(k))) }
      assert.equal(api.tipos[api.leitura](misturada), false)
      assert.throws(() => c.conferir(leituraSchema, misturada, tipo))
      c.conferir(leituraSchema, { ...body, extraIgnorado: 1 }, tipo)
      if (typeof body[campo] === 'number') {
        const negativo = { ...body, [campo]: -2 }
        assert.equal(api.tipos[api.leitura](negativo), true)
        c.conferir(leituraSchema, negativo, 'Não impor faixa física inexistente')
      }
    }
    const body = Object.values(leituras)[0].value
    for (const timestamp of ['2026-02-30T12:00:00Z', '2026-12-02T12:00:00', '2026-12-02T12:00:00.1234Z', '2026-12-02T24:00:00Z']) {
      assert.equal(parseSensorTimestamp(timestamp), null)
      assert.throws(() => c.conferir(leituraSchema, { ...body, timestamp }, 'timestamp'))
    }
    c.conferir(leituraSchema, { ...body, timestamp: '2026-12-02T09:00:00.1-03:00' }, 'fuso válido')
    if (api.nome === 'qualidade-ar') for (const proibido of ['estacao', 'no3']) {
      assert.throws(() => c.conferir(leituraSchema, { ...body, [proibido]: null }, 'legado rejeitado'))
      assert.equal(api.tipos[api.leitura]({ ...body, [proibido]: null }), false)
    }
  })

  test(`OpenAPI ${api.nome}: erros HTTP reais, parser e prontidão sem banco`, async t => {
    t.mock.method(console, 'error', () => {})
    const c = await carregarContrato(api.nome)
    const falhar = async () => { throw new Error('Dependência de teste indisponível') }
    const prisma = { [api.modelo]: { findMany: falhar, findUnique: falhar, create: falhar },
      [api.nome === 'qualidade-ar' ? 'qualidadeAr' : api.nome]: { findMany: falhar }, $queryRaw: falhar }
    const url = await abrirHttp(t, api.app(prisma, undefined, { listar: falhar }))
    const verificar = async (route, method, r, status) => conferirResposta(c, route, method, await r, status)
    await verificar('/health/live', 'get', fetch(url + '/health/live'), 200)
    await verificar('/health/ready', 'get', fetch(url + '/health/ready'), 503)
    for (const route of ['/get/sensores', `/get/${api.nome}`, '/get/alertas']) await verificar(route, 'get', fetch(url + route), 500)
    for (const route of ['/send/sensor', `/send/${api.nome}`]) {
      const exemplo = Object.values(c.documento.paths[route].post.requestBody.content['application/json'].examples)[0].value
      await verificar(route, 'post', post(url + route, {}), 400)
      await verificar(route, 'post', post(url + route, exemplo), 500)
      const malformed = await fetch(url + route, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{' })
      await verificar(route, 'post', malformed, 400)
      const grande = await fetch(url + route, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texto: 'x'.repeat(110000) }) })
      await verificar(route, 'post', grande, 413)
    }
    if (api.nome === 'qualidade-ar') {
      const route = '/get/qualidade-ar/media-estacoes'
      for (const query of ['?de=x&de=y', '?sensorId=1', '?de=2026-12-02T12:00:00Z&ate=2026-12-01T12:00:00Z']) {
        await verificar(route, 'get', fetch(url + route + query), 400)
      }
      await verificar(route, 'get', fetch(url + route), 500)
    }
  })
}

test('OpenAPI worker: domínio inválido, banco fora, readiness e liveness reais', async t => {
  t.mock.method(console, 'error', () => {})
  const c = await carregarContrato('worker-alertas')
  const falhar = async () => { throw new Error('Falha simulada') }
  const url = await abrirHttp(t, createWorkerApp({ listar: falhar }, falhar))
  await conferirResposta(c, '/health/live', 'get', await fetch(url + '/health/live'), 200)
  await conferirResposta(c, '/health/ready', 'get', await fetch(url + '/health/ready'), 503)
  await conferirResposta(c, '/interno/alertas/{dominio}', 'get', await fetch(url + '/interno/alertas/ALAGAMENTO'), 500)
  await conferirResposta(c, '/interno/alertas/{dominio}', 'get', await fetch(url + '/interno/alertas/invalido'), 400)
})

test('Evento v1: JSON Schema, três domínios, campos extras e rejeições do consumidor', async () => {
  const evento = await carregarEvento()
  for (const e of evento.schema.examples) {
    evento.conferir(e)
    assert.equal(lerEvento(JSON.stringify(e)).dominio, e.dominio)
    const extra = { ...e, desconhecido: 'ignorado' }
    evento.conferir(extra); assert.equal(lerEvento(JSON.stringify(extra)).dominio, e.dominio)
  }
  const base = evento.schema.examples[0]
  for (const e of [{ ...base, versao: 2 }, { ...base, dominio: 'OUTRO' }, { ...base, sensorId: 0 }, { ...base, leituraId: 2147483648 }, { ...base, timestamp: 'sem-fuso' }, { ...base, valor: '1' }]) {
    assert.equal(evento.validar(e), false)
    assert.throws(() => lerEvento(JSON.stringify(e)))
  }
})

test('Visualizador: contratos/assets locais, sem publicação de arquivos do projeto', async t => {
  const server = criarServidorDocs(); server.listen(0, '127.0.0.1')
  const { once } = await import('node:events'); await once(server, 'listening')
  t.after(() => new Promise(resolve => { server.close(resolve); server.closeAllConnections() }))
  const url = `http://127.0.0.1:${server.address().port}`
  const html = await (await fetch(url)).text()
  assert.match(html, /supportedSubmitMethods: \[\]/)
  assert.match(html, /validatorUrl: null/)
  for (const route of [...nomesContratos.map(n => `/${n}.openapi.json`), '/evento-alerta-v1.schema.json', '/swagger-ui.css', '/swagger-ui-bundle.js', '/swagger-ui-standalone-preset.js']) {
    const r = await fetch(url + route); assert.equal(r.status, 200); assert.ok((await r.text()).length)
  }
  for (const route of ['/.env', '/README.md', '/package.json', '/%2e%2e/.env']) assert.equal((await fetch(url + route)).status, 404)
  assert.equal((await fetch(url, { method: 'POST' })).status, 405)
})
