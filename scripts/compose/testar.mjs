// Testa somente um projeto Docker novo, com credenciais sintéticas e portas aleatórias.
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir, writeFile, appendFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { setTimeout as esperar } from 'node:timers/promises'
import { createClient } from 'redis'
import { connect } from 'amqplib'
import { carregarContrato } from '../openapi/validar.mjs'

const root = fileURLToPath(new URL('../../', import.meta.url))
const flags = process.argv.slice(2)
if (flags.some(f => !['--suite', '--navegador', '--manter'].includes(f))) throw new Error('Use --suite, --navegador e/ou --manter')
const projeto = 'aps-app06-' + randomBytes(6).toString('hex')
const pasta = path.join(root, 'output', 'compose', projeto)
const privado = path.join(root, '.local', 'compose', projeto)
await mkdir(pasta, { recursive: true }); await mkdir(privado, { recursive: true, mode: 0o700 })
const envFile = path.join(privado, 'ambiente.env'), overrideFile = path.join(privado, 'teste.yaml')
const env = { POSTGRES_USER: 'postgres', POSTGRES_DB: 'aps', DB_PORT: '0', ALAGAMENTO_API_PORT: '0', QUALIDADE_AR_API_PORT: '0', TRANSITO_API_PORT: '0', GATEWAY_PORT: '0', REDIS_PORT: '0', AMQP_PORT: '0', RABBITMQ_DEFAULT_USER: 'aps', COMPOSE_LEGADO_MIGRADO: '0', COMPOSE_PROFILES: '', ALERTA_NIVEL_CORREGO_CM: '150', ALERTA_MP25: '35', ALERTA_OCUPACAO: '0.80' }
for (const key of ['POSTGRES_PASSWORD', 'MIGRATION_DB_PASSWORD', 'ALAGAMENTO_DB_PASSWORD', 'QUALIDADE_AR_DB_PASSWORD', 'TRANSITO_DB_PASSWORD', 'ALERTAS_DB_PASSWORD', 'RABBITMQ_DEFAULT_PASS']) env[key] = randomBytes(18).toString('hex')
function urlBanco(user, password, host, port, db, schema) {
  const u = new URL(`postgresql://${host}:${port}/aps`)
  u.username = encodeURIComponent(user); u.password = encodeURIComponent(password); u.pathname = '/' + encodeURIComponent(db); u.searchParams.set('schema', schema)
  return u.toString()
}
for (const schema of ['alagamento', 'qualidade_ar', 'transito', 'alertas']) {
  env[`COMPOSE_${schema.toUpperCase()}_DATABASE_URL`] = urlBanco('aps_' + schema, env[schema.toUpperCase() + '_DB_PASSWORD'], 'db', 5432, 'aps', schema)
  env[`COMPOSE_MIGRATION_DATABASE_URL_${schema.toUpperCase()}`] = urlBanco('aps_migracao', env.MIGRATION_DB_PASSWORD, 'db', 5432, 'aps', schema)
}
const amqp = new URL('amqp://fila:5672?heartbeat=5'); amqp.username = 'aps'; amqp.password = env.RABBITMQ_DEFAULT_PASS
env.COMPOSE_RABBITMQ_URL = amqp.toString()
await writeFile(envFile, Object.entries(env).map(([k, v]) => `${k}=${v}`).join('\n') + '\n', { mode: 0o600, flag: 'wx' })
// Segundo PostgreSQL é exclusivo das fixtures da suíte; roles são globais por instância.
// Ele nunca compartilha as roles/dados do PostgreSQL da pilha testada.
await writeFile(overrideFile, `services:
  worker-alertas:
    ports: ['127.0.0.1:0:3004']
  validacao-db:
    image: postgres:16.14-bookworm
    environment:
      POSTGRES_PASSWORD: \${POSTGRES_PASSWORD}
    ports: ['127.0.0.1:0:5432']
    tmpfs: ['/var/lib/postgresql/data']
    healthcheck:
      test: [CMD, pg_isready, -U, postgres]
      interval: 2s
      timeout: 3s
      retries: 30
`, { mode: 0o600, flag: 'wx' })

const senhas = Object.entries(env).filter(([k]) => /PASSWORD|DEFAULT_PASS/.test(k)).map(([, v]) => v)
function ocultar(s) {
  for (const senha of senhas) s = s.split(senha).join('[senha omitida]')
  return s.replace(/\x1b\[[0-9;]*m/g, '').replace(/(?:postgres(?:ql)?|amqps?):\/\/[^\s"']+/g, '[conexao omitida]')
}
async function executar(cmd, args, extraEnv = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(cmd, args, { cwd: root, env: { ...process.env, ...extraEnv, BUILDKIT_PROGRESS: 'plain' }, stdio: ['ignore', 'pipe', 'pipe'] })
    let out = '', err = ''
    child.stdout.on('data', b => { out += b }); child.stderr.on('data', b => { err += b })
    child.on('error', reject)
    child.on('close', async code => {
      try {
        await appendFile(path.join(pasta, 'comandos.log'), ocultar(out + err) + '\n')
        resolve({ code, out, err })
      } catch (error) { reject(error) }
    })
  })
}
const base = ['compose', '--env-file', envFile, '-p', projeto, '-f', 'docker-compose.yml', '-f', overrideFile]
async function compose(args, aceitarFalha = false) {
  // Variáveis exportadas na sessão não podem substituir as credenciais/portas do laboratório.
  const r = await executar('docker', [...base, ...args], env)
  if (r.code && !aceitarFalha) throw new Error(`Comando Docker não concluído: ${args[0]}; confira comandos.log sanitizado`)
  return r
}
async function porta(servico, interna) {
  const r = await compose(['port', servico, String(interna)])
  const numero = Number(r.out.trim().split(':').at(-1))
  if (!Number.isInteger(numero) || numero < 1) throw new Error('Porta de teste não disponível')
  return numero
}
const resumo = { projeto, tipo: 'pilha_real_isolada', inicio: new Date().toISOString(), etapas: [], manter: flags.includes('--manter') }
function ok(etapa) { resumo.etapas.push({ etapa, status: 'aprovado' }); console.log(`[APP-06] ${etapa}: OK`) }
async function aguardar(fn, descricao, prazo = 60000) {
  const fim = Date.now() + prazo
  while (Date.now() < fim) { try { if (await fn()) return } catch {} await esperar(500) }
  throw new Error('Prazo excedido: ' + descricao)
}
let gateway, workerUrl, redis, conexao
async function http(route, method = 'GET', body) {
  const r = await fetch(gateway + route, { method, headers: { 'Content-Type': 'application/json' }, ...(body === undefined ? {} : { body: JSON.stringify(body) }), signal: AbortSignal.timeout(10000) })
  const tipo = r.headers.get('content-type') ?? ''
  return { status: r.status, headers: r.headers, body: tipo.includes('application/json') ? await r.json() : await r.text() }
}
async function sql(query) {
  const r = await compose(['exec', '-T', 'db', 'psql', '-U', 'postgres', '-d', 'aps', '-tAc', query])
  return r.out.trim()
}
const dominios = [
  { slug: 'alagamento', schema: 'alagamento', dominio: 'ALAGAMENTO', sensorAlerta: 'NIVEL_CORREGO' },
  { slug: 'qualidade-ar', schema: 'qualidade_ar', dominio: 'QUALIDADE_AR', sensorAlerta: 'MP25' },
  { slug: 'transito', schema: 'transito', dominio: 'TRANSITO', sensorAlerta: 'OCUPACAO' }
]

try {
  console.log(`[APP-06] Projeto isolado: ${projeto}. Preparando imagens e serviços…`)
  await compose(['config', '--quiet'])
  await compose(['up', '--build', '-d', '--wait', '--wait-timeout', '240'])
  gateway = `http://127.0.0.1:${await porta('gateway', 8080)}`
  workerUrl = `http://127.0.0.1:${await porta('worker-alertas', 3004)}`
  resumo.gateway = gateway
  ok('Pilha completa saudável, provisionamento e migrations')
  if ((await http('/')).status !== 200) throw new Error('Cliente não acessível pelo gateway')
  for (const d of dominios) {
    const contrato = await carregarContrato(d.slug)
    d.leituras = []
    for (const [tipo, { value: cadastro }] of Object.entries(contrato.documento.paths['/send/sensor'].post.requestBody.content['application/json'].examples)) {
      const s = await http(`/${d.slug}/send/sensor`, 'POST', { ...cadastro, nome: projeto + '-' + tipo })
      if (s.status !== 201) throw new Error('Cadastro de teste não foi criado')
      const entrada = contrato.documento.paths[`/send/${d.slug}`].post.requestBody.content['application/json'].examples[tipo].value
      const payload = { ...entrada, sensorId: s.body.id }
      const l = await http(`/${d.slug}/send/${d.slug}`, 'POST', payload)
      if (l.status !== 201) throw new Error('Leitura de teste não foi criada')
      contrato.conferir(contrato.documento.components.schemas.Leitura, l.body, 'Resposta da pilha real')
      d.leituras.push(l.body)
      if (tipo === d.sensorAlerta) { d.payloadAlerta = payload; d.leituraAlerta = l.body }
    }
    await aguardar(async () => (await http(`/${d.slug}/get/alertas`)).body.length === 1, 'alerta ' + d.slug)
    for (const recurso of ['sensores', d.slug, 'alertas']) {
      const r = await http(`/${d.slug}/get/${recurso}`)
      if (r.status !== 200 || !r.headers.get('x-pod') || r.headers.get('x-versao') !== 'app06-v1') throw new Error('GET/headers inválidos na pilha real')
    }
  }
  ok('Dez tipos persistidos, nove consultas pelo gateway e três alertas assíncronos')
  redis = createClient({ url: `redis://127.0.0.1:${await porta('cache', 6379)}` }); redis.on('error', () => {}); await redis.connect()
  for (const d of dominios) {
    const chave = `aps:${d.slug}:sensores:v1`
    if (!(await redis.get(chave)) || await redis.ttl(chave) < 1) throw new Error('Cache de sensores não preenchido')
    const tipo = d.sensorAlerta
    await http(`/${d.slug}/send/sensor`, 'POST', { nome: projeto + '-invalidacao', tipo, ...(d.slug === 'qualidade-ar' ? { estacao: 'Teste' } : {}) })
    if (await redis.exists(chave)) throw new Error('Cadastro não invalidou a chave de cache')
  }
  ok('Redis real: cache, TTL e invalidação de cadastro')
  await compose(['stop', 'fila'])
  await aguardar(async () => (await fetch(workerUrl + '/health/ready')).status === 503, 'worker perceber broker fora')
  const pendente = await http('/alagamento/send/alagamento', 'POST', dominios[0].payloadAlerta)
  if (pendente.status !== 201 || Number(await sql('SELECT count(*) FROM alagamento."TarefaAlerta"')) < 1) throw new Error('POST/tarefa não preservados durante falha do broker')
  if ((await http('/alagamento/health/ready')).status !== 200) throw new Error('API perdeu prontidão por causa do broker')
  await compose(['start', 'fila'])
  await aguardar(async () => (await http('/alagamento/get/alertas')).body.length === 2, 'processar tarefa após retorno da fila')
  await aguardar(async () => Number(await sql('SELECT count(*) FROM alagamento."TarefaAlerta"')) === 0, 'outbox confirmada')
  dominios[0].leituras.push(pendente.body)
  ok('Broker fora: POST 201 e outbox preservados; alerta após recuperação')
  const amqpHost = new URL(amqp); amqpHost.hostname = '127.0.0.1'; amqpHost.port = String(await porta('fila', 5672))
  conexao = await connect(amqpHost.toString()); conexao.on('error', () => {})
  const canal = await conexao.createConfirmChannel(); canal.on('error', () => {})
  const e = { versao: 1, dominio: 'ALAGAMENTO', leituraId: pendente.body.id, sensorId: pendente.body.sensorId, valor: pendente.body.nivelCorregoCm, timestamp: pendente.body.timestamp }
  for (let i = 0; i < 2; i++) canal.sendToQueue('aps.alertas.v1', Buffer.from(JSON.stringify(e)), { persistent: true })
  canal.sendToQueue('aps.alertas.v1', Buffer.from('invalido'), { persistent: true }); await canal.waitForConfirms()
  await aguardar(async () => (await canal.checkQueue('aps.alertas.invalidos.v1')).messageCount === 1, 'fila de inválidos')
  if ((await http('/alagamento/get/alertas')).body.length !== 2) throw new Error('Reentrega duplicou alerta')
  await conexao.close(); conexao = undefined
  ok('Reentrega idempotente e mensagem inválida na DLQ')
  await sql('CREATE TABLE public."MarcadorLegadoTeste" (id integer)')
  const recusado = await compose(['run', '--rm', '--no-deps', 'provisionar'], true)
  if (!recusado.code || !(recusado.out + recusado.err).includes('BANCO_LEGADO')) throw new Error('Guarda de legado não bloqueou inicialização')
  await sql('DROP TABLE public."MarcadorLegadoTeste"')
  ok('Banco com tabela pública recusado sem mudanças de senha/dados')
  await compose(['stop', 'db'])
  for (const d of dominios) {
    if ((await http(`/${d.slug}/health/live`)).status !== 200 || (await http(`/${d.slug}/health/ready`)).status !== 503) throw new Error('Probes não diferenciam banco indisponível')
  }
  await compose(['up', '-d', '--force-recreate', '--no-deps', '--wait', '--wait-timeout', '90', 'db'])
  await aguardar(async () => (await http('/alagamento/health/ready')).status === 200, 'recuperar conexão PostgreSQL')
  ok('Liveness/prontidão distintas e recriação do banco com volume retido')
  await redis.close(); redis = undefined
  await compose(['down'])
  await compose(['up', '-d', '--wait', '--wait-timeout', '180'])
  // Portas aleatórias podem mudar ao recriar containers; descobrir novamente.
  gateway = `http://127.0.0.1:${await porta('gateway', 8080)}`; resumo.gateway = gateway
  workerUrl = `http://127.0.0.1:${await porta('worker-alertas', 3004)}`
  for (const d of dominios) {
    const r = await http(`/${d.slug}/get/${d.slug}`)
    if (r.status !== 200 || !d.leituras.every(l => r.body.some(s => s.id === l.id && s.sensorId === l.sensorId && s.timestamp === l.timestamp))) throw new Error('Leitura perdida após recriar a pilha')
  }
  if ((await http('/alagamento/get/alertas')).body.length !== 2) throw new Error('Alerta perdido após reinicialização')
  if (!/aps\.alertas\.invalidos\.v1\s+1(?:\r?\n|$)/.test((await compose(['exec', '-T', 'fila', 'rabbitmqctl', '-q', 'list_queues', 'name', 'messages'])).out)) throw new Error('Mensagem da fila durável não preservada')
  ok('Down/up sem -v preservou leituras, alertas, contas e filas')
  if (flags.includes('--suite')) {
    await compose(['exec', '-T', 'fila', 'rabbitmqctl', 'add_vhost', 'validacao-app06'])
    await compose(['exec', '-T', 'fila', 'rabbitmqctl', 'set_permissions', '-p', 'validacao-app06', 'aps', '.*', '.*', '.*'])
    const rabbitTest = new URL(amqp); rabbitTest.hostname = '127.0.0.1'; rabbitTest.port = String(await porta('fila', 5672)); rabbitTest.pathname = '/validacao-app06'
    const dbTest = urlBanco('postgres', env.POSTGRES_PASSWORD, '127.0.0.1', await porta('validacao-db', 5432), 'postgres', 'public')
    const r = await executar('npm', ['test'], { TEST_ADMIN_DATABASE_URL: dbTest, TEST_DATABASE_URL: dbTest, TEST_REDIS_URL: `redis://127.0.0.1:${await porta('cache', 6379)}/1`, TEST_RABBITMQ_URL: rabbitTest.toString() })
    await writeFile(path.join(pasta, 'suite-node.log'), ocultar(r.out + r.err))
    if (r.code) throw new Error('Suíte com serviços reais apresentou falhas; consultar suite-node.log')
    resumo.suite = (r.out + r.err).split('\n').filter(l => /(?:tests|pass|fail|skipped) \d/.test(l)).slice(-4)
    ok('Build, tipos e suíte completa com PostgreSQL exclusivo, Redis DB1 e vhost exclusivo')
  }
  if (flags.includes('--navegador')) {
    const { chromium } = await import('@playwright/test')
    const browser = await chromium.launch({ channel: 'chrome', headless: true })
    try {
      const page = await browser.newPage({ viewport: { width: 1366, height: 900 } })
      const pedidos = []
      page.on('request', r => { if (r.url().includes('/get/')) pedidos.push(r.url()) })
      await page.goto(gateway)
      for (const d of dominios) {
        await page.getByLabel('Domínio').selectOption(d.slug)
        for (const recurso of ['sensores', 'leituras', 'alertas']) {
          await page.getByLabel('Consultar', { exact: true }).selectOption(recurso)
          await page.locator('#tabela-container').waitFor({ state: 'visible' })
          if (await page.locator('#estado.erro').isVisible()) throw new Error('Cliente real apresentou erro')
        }
      }
      if (pedidos.some(u => new URL(u).origin !== gateway)) throw new Error('Cliente saiu da origem do gateway')
      await page.screenshot({ path: path.join(pasta, 'cliente-real.png'), fullPage: true })
      const mobile = await browser.newPage({ viewport: { width: 375, height: 812 } })
      await mobile.goto(gateway)
      await mobile.getByLabel('Domínio').selectOption('transito')
      await mobile.getByLabel('Consultar', { exact: true }).selectOption('alertas')
      await mobile.locator('#tabela-container').waitFor({ state: 'visible' })
      await mobile.screenshot({ path: path.join(pasta, 'cliente-mobile-real.png'), fullPage: true })
      await writeFile(path.join(pasta, 'rede-cliente.json'), JSON.stringify(pedidos, null, 2))
      resumo.navegador = await browser.version()
    } finally { await browser.close() }
    ok('Cliente no navegador com APIs, banco, cache e fila reais pelo gateway')
  }
  resumo.status = 'aprovado'
} catch (error) {
  resumo.status = 'falhou'; resumo.erro = ocultar(error.message)
  console.error(`[APP-06] ${resumo.erro}`)
  await compose(['logs', '--no-color', '--tail', '60'], true).catch(() => {})
  process.exitCode = 1
} finally {
  await redis?.close().catch(() => {}); await conexao?.close().catch(() => {})
  if (!flags.includes('--manter')) await compose(['down', '--remove-orphans'], true).catch(() => {})
  resumo.fim = new Date().toISOString()
  await writeFile(path.join(pasta, 'resumo.json'), JSON.stringify(resumo, null, 2) + '\n')
  console.log(`[APP-06] Evidências: output/compose/${projeto}/. Ambiente privado: .local/compose/${projeto}/. Volumes retidos.`)
}
