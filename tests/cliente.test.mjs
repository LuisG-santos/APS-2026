import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { load, loadAll } from 'js-yaml'
import { DOMINIOS, MAX_LINHAS, caminhoConsulta, validarLista, ordenarLista } from '../cliente-web/public/app.mjs'
import { criarServidorCliente } from '../cliente-web/server.mjs'
import { abrirHttp } from './openapi.helpers.mjs'

test('cliente: nove caminhos usam somente prefixos relativos do gateway', () => {
  for (const dominio of Object.keys(DOMINIOS)) {
    for (const recurso of ['sensores', 'leituras', 'alertas']) assert.equal(caminhoConsulta(dominio, recurso), `/${dominio}/get/${recurso === 'leituras' ? dominio : recurso}`)
  }
  for (const [d, r] of [['http://banco', 'sensores'], ['__proto__', 'sensores'], ['alagamento', 'constructor']]) assert.throws(() => caminhoConsulta(d, r))
})

for (const dominio of Object.keys(DOMINIOS)) test(`cliente ${dominio}: exemplos do contrato e respostas inválidas`, async () => {
  const spec = JSON.parse(await readFile(new URL(`../docs/openapi/${dominio}.openapi.json`, import.meta.url), 'utf8'))
  for (const recurso of ['sensores', 'leituras', 'alertas']) {
    const exemplos = spec.paths[caminhoConsulta(dominio, recurso).slice(dominio.length + 1)].get.responses['200'].content['application/json'].examples
    const lista = Object.values(exemplos).find(e => e.value.length).value
    assert.equal(validarLista(lista, dominio, recurso), true)
    assert.equal(validarLista([], dominio, recurso), true)
    for (const invalido of [{}, null, [null], [{ ...lista[0], id: 0 }], [{ ...lista[0], createdAt: '2026-02-30T12:00:00.000Z' }]]) assert.equal(validarLista(invalido, dominio, recurso), false)
    if (recurso === 'alertas') assert.equal(validarLista([{ ...lista[0], dominio: 'OUTRO' }], dominio, recurso), false)
    if (recurso === 'leituras') {
      assert.equal(validarLista([{ ...lista[0], sensorId: 1000 }], dominio, recurso), false)
      const campo = Object.values(DOMINIOS[dominio].medidas)[1][0]
      assert.equal(validarLista([{ ...lista[0], [campo]: 123 }], dominio, recurso), false)
    }
  }
})

test('cliente: ordena dados sem alterar a resposta e usa limite visual explícito', () => {
  const lista = [{ id: 1, timestamp: '2026-12-01T12:00:00Z' }, { id: 2, timestamp: '2026-12-02T12:00:00Z' }, { id: 3, timestamp: '2026-12-02T12:00:00Z' }]
  assert.deepEqual(ordenarLista(lista, 'leituras').map(r => r.id), [3, 2, 1])
  assert.deepEqual(lista.map(r => r.id), [1, 2, 3])
  assert.equal(MAX_LINHAS, 100)
})

test('cliente: arquivos públicos, probes, headers, rotas inexistentes e métodos', async t => {
  const url = await abrirHttp(t, criarServidorCliente())
  for (const p of ['/', '/styles.css', '/app.mjs', '/health/live', '/health/ready']) {
    const r = await fetch(url + p); assert.equal(r.status, 200); assert.ok(r.headers.get('x-pod')); assert.ok(r.headers.get('content-security-policy')); await r.text()
  }
  for (const p of ['/.env', '/server.mjs', '/package.json', '/alagamento/get/sensores', '/%2e%2e/.env']) assert.equal((await fetch(url + p)).status, 404)
  assert.equal((await fetch(url, { method: 'POST' })).status, 405)
  assert.equal((await fetch(url, { method: 'HEAD' })).status, 200)
})

test('cliente: Service, Ingress e gateway Compose apontam para os destinos corretos', async () => {
  const ler = async p => readFile(new URL('../' + p, import.meta.url), 'utf8')
  const recursos = loadAll(await ler('k8s/14-cliente-web.yaml'))
  const service = recursos.find(r => r.kind === 'Service'), deploy = recursos.find(r => r.kind === 'Deployment')
  assert.equal(service.metadata.name, 'cliente-web'); assert.equal(service.spec.ports[0].port, 8080)
  assert.equal(deploy.spec.template.spec.containers[0].image, 'aps-cliente:app05-v1')
  assert.equal(deploy.spec.template.spec.containers[0].securityContext.runAsNonRoot, true)
  const ingress = loadAll(await ler('k8s/08-gateway.yaml')).find(r => r.kind === 'Ingress')
  const paths = ingress.spec.rules[0].http.paths
  for (const [p, svc] of [['/alagamento', 'api-alagamento'], ['/qualidade-ar', 'api-qualidade-ar'], ['/transito', 'api-transito'], ['/', 'cliente-web']]) assert.equal(paths.find(r => r.path === p).backend.service.name, svc)
  const gateway = load(await ler('gateway/dynamic.yaml'))
  assert.equal(gateway.http.services.cliente.loadBalancer.servers[0].url, 'http://cliente-web:8080')
  for (const dominio of Object.keys(DOMINIOS)) assert.ok(gateway.http.routers[dominio].priority > gateway.http.routers.cliente.priority)
  const compose = load(await ler('docker-compose.yml'))
  assert.equal(compose.services['cliente-web'].image, deploy.spec.template.spec.containers[0].image)
  assert.ok(compose.services.gateway.depends_on['cliente-web'])
})
