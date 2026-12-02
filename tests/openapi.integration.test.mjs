import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bancoIsolado } from './isolamento.fixture.mjs'
import { carregarContrato } from '../scripts/openapi/validar.mjs'
import { abrirHttp, conferirResposta, post } from './openapi.helpers.mjs'
import { createApp as alagamento } from '../dist/api-alagamento-inundacao/app.js'
import { createApp as qualidade } from '../dist/api-qualidade-do-ar/app.js'
import { createApp as transito } from '../dist/api-transito-e-transporte/app.js'
import { createWorkerApp } from '../dist/shared/alertas/app.js'
import { createAlertasRepository } from '../dist/shared/alertas/alertas.repository.js'
import { createAlertasService } from '../dist/shared/alertas/alertas.service.js'
import { createClienteAlertas } from '../dist/shared/alertas/cliente.js'

test('OpenAPI + PostgreSQL: todos os tipos e rotas, JSON real, 400/404/409, nulls e alertas por HTTP', { skip: !process.env.TEST_ADMIN_DATABASE_URL }, async t => {
  const f = await bancoIsolado(t); await f.preparar(false)
  const clients = f.clients()
  const repo = createAlertasRepository(clients.alertas), service = createAlertasService(repo)
  // HTTP e SQL são reais; o consumo AMQP não faz parte desta verificação de contrato.
  const workerUrl = await abrirHttp(t, createWorkerApp(service, () => repo.verificarConexao()))
  const worker = await carregarContrato('worker-alertas')
  for (const path of ['/health/live', '/health/ready']) await conferirResposta(worker, path, 'get', await fetch(workerUrl + path), 200)
  for (const [nome, app, prisma] of [['alagamento', alagamento, clients.alagamento], ['qualidade-ar', qualidade, clients.qualidade], ['transito', transito, clients.transito]]) {
    const c = await carregarContrato(nome)
    const url = await abrirHttp(t, app(prisma, undefined, createClienteAlertas(workerUrl)))
    async function conferir(path, method, request, status) { return conferirResposta(c, path, method, await request, status) }
    for (const path of ['/health/live', '/health/ready']) await conferir(path, 'get', fetch(url + path), 200)
    for (const path of ['/get/sensores', `/get/${nome}`, '/get/alertas']) assert.deepEqual(await conferir(path, 'get', fetch(url + path), 200), [])
    const entradaSensor = c.documento.paths['/send/sensor'].post.requestBody.content['application/json'].examples
    const entradaLeitura = c.documento.paths[`/send/${nome}`].post.requestBody.content['application/json'].examples
    let primeira, paraAlerta
    for (const [tipo, { value: cadastro }] of Object.entries(entradaSensor)) {
      const sensor = await conferir('/send/sensor', 'post', post(url + '/send/sensor', { ...cadastro, nome: `  ${cadastro.nome}  ` }), 201)
      assert.equal(sensor.nome, cadastro.nome)
      await conferir('/send/sensor', 'post', post(url + '/send/sensor', cadastro), 409)
      const body = { ...entradaLeitura[tipo].value, sensorId: sensor.id, extraIgnorado: true }
      const leitura = await conferir(`/send/${nome}`, 'post', post(url + `/send/${nome}`, body), 201)
      assert.equal(leitura.sensorId, sensor.id); assert.deepEqual(leitura.sensor, sensor)
      assert.equal(leitura.timestamp, new Date(body.timestamp).toISOString())
      const campo = Object.keys(entradaLeitura[tipo].value).find(k => !['sensorId', 'timestamp'].includes(k))
      for (const k of Object.keys(c.documento.components.schemas.LeituraEntrada.properties).filter(k => !['sensorId', 'timestamp'].includes(k))) assert.equal(leitura[k], k === campo ? body[k] : null)
      await conferir(`/send/${nome}`, 'post', post(url + `/send/${nome}`, { ...body, sensorId: 2147483647 }), 404)
      await conferir(`/send/${nome}`, 'post', post(url + `/send/${nome}`, { ...body, timestamp: '2026-02-30T00:00:00Z' }), 400)
      primeira ??= { body, leitura, campo }
      if (['NIVEL_CORREGO', 'MP25', 'OCUPACAO'].includes(tipo)) paraAlerta = { leitura, valor: body[campo] }
    }
    const todos = await conferir(`/get/${nome}`, 'get', fetch(url + `/get/${nome}`), 200)
    assert.equal(todos.length, Object.keys(entradaLeitura).length)
    await conferir('/get/sensores', 'get', fetch(url + '/get/sensores'), 200)
    const outra = Object.values(entradaLeitura).map(e => e.value).find(e => !(primeira.campo in e))
    const incompat = { sensorId: primeira.body.sensorId, timestamp: primeira.body.timestamp, ...Object.fromEntries(Object.entries(outra).filter(([k]) => !['sensorId', 'timestamp'].includes(k))) }
    await conferir(`/send/${nome}`, 'post', post(url + `/send/${nome}`, incompat), 400)
    const dominio = c.documento.components.schemas.Alerta.properties.dominio.enum[0]
    await service.processar({ dominio, sensorId: paraAlerta.leitura.sensorId, leituraId: paraAlerta.leitura.id, valor: paraAlerta.valor, timestamp: new Date(paraAlerta.leitura.timestamp) })
    const alertas = await conferir('/get/alertas', 'get', fetch(url + '/get/alertas?dominio=outro'), 200)
    assert.ok(alertas.every(a => a.dominio === dominio)); assert.equal(alertas.length, 1)
    const internos = await conferirResposta(worker, '/interno/alertas/{dominio}', 'get', await fetch(workerUrl + `/interno/alertas/${dominio}`), 200)
    assert.deepEqual(internos, alertas)
    if (nome === 'qualidade-ar') {
      const path = '/get/qualidade-ar/media-estacoes'
      const resumo = await conferir(path, 'get', fetch(url + path + '?de=2026-12-02T00:00:00Z&ate=2026-12-03T00:00:00Z'), 200)
      assert.deepEqual(resumo.estacoes, [{ estacao: 'Centro', quantidade: 1, mediaMp25: 40 }])
      const vazio = await conferir(path, 'get', fetch(url + path + '?de=2000-01-01T00:00:00Z&ate=2000-01-02T00:00:00Z'), 200)
      assert.deepEqual(vazio.estacoes, [])
    }
  }
})
