import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFile } from 'node:fs/promises'
import { load } from 'js-yaml'
import { prepararBanco, configuracao } from '../scripts/banco/preparar-compose.mjs'

function banco({ publicas = [], schemas = [], roles = [] } = {}) {
  let escritas = 0
  const tx = {
    $queryRawUnsafe: async sql => sql.includes('pg_advisory') ? [{ locked: true }] : sql.includes('FROM pg_tables') ? publicas : sql.includes('SELECT nspname') ? schemas : sql.includes('SELECT rolname') ? roles : [],
    $executeRawUnsafe: async () => { escritas++; return 0 }
  }
  return { db: { $transaction: fn => fn(tx) }, escritas: () => escritas }
}

test('Compose: banco legado não recebe provisionamento automático', async () => {
  const f = banco({ publicas: [{ tablename: 'Alagamento' }] })
  await assert.rejects(prepararBanco(f.db, {}), /BANCO_LEGADO/)
  assert.equal(f.escritas(), 0)
})
test('Compose: preparação parcial é recusada sem trocar senhas', async () => {
  const f = banco({ schemas: [{ nome: 'alagamento', dono: 'aps_migracao' }] })
  await assert.rejects(prepararBanco(f.db, {}), /PREPARACAO_PARCIAL/)
  assert.equal(f.escritas(), 0)
})
test('Compose: reutilização válida é somente leitura e exige confirmação para legado', async () => {
  const schemas = ['alagamento', 'qualidade_ar', 'transito', 'alertas'].map(nome => ({ nome, dono: 'aps_migracao' }))
  const roles = Array.from({ length: 5 }, () => ({ inseguro: false }))
  const f = banco({ publicas: [{ tablename: 'Alagamento' }], schemas, roles })
  assert.equal(await prepararBanco(f.db, {}, true), 'existente'); assert.equal(f.escritas(), 0)
  const inseguro = banco({ schemas, roles: [{ inseguro: true }, ...roles.slice(1)] })
  await assert.rejects(prepararBanco(inseguro.db, {}), /PRIVILEGIOS_INVALIDOS/)
})
test('Compose: configuração administrativa rejeita URLs divergentes antes de usar o banco', () => {
  const env = { POSTGRES_USER: 'postgres', POSTGRES_PASSWORD: 'senha-admin-de-teste', POSTGRES_DB: 'aps' }
  for (const key of ['MIGRATION_DB_PASSWORD', 'ALAGAMENTO_DB_PASSWORD', 'QUALIDADE_AR_DB_PASSWORD', 'TRANSITO_DB_PASSWORD', 'ALERTAS_DB_PASSWORD']) env[key] = 'senha-sintetica-de-teste'
  for (const schema of ['alagamento', 'qualidade_ar', 'transito', 'alertas']) for (const modo of ['MIGRATION', 'RUNTIME']) {
    env[`${modo}_DATABASE_URL_${schema.toUpperCase()}`] = `postgresql://${modo === 'MIGRATION' ? 'aps_migracao' : 'aps_' + schema}:senha-sintetica-de-teste@db:5432/aps?schema=${schema}`
  }
  assert.equal(configuracao(env).conexoes.length, 8)
  assert.throws(() => configuracao({ ...env, RUNTIME_DATABASE_URL_TRANSITO: env.RUNTIME_DATABASE_URL_TRANSITO.replace('@db:', '@outro:') }))
  assert.throws(() => configuracao({ ...env, TRANSITO_DB_PASSWORD: 'outra-senha-de-teste' }))
})
test('Compose: pilha completa, volumes, dependências e credenciais por serviço', async () => {
  const c = load(await readFile(new URL('../docker-compose.yml', import.meta.url), 'utf8'))
  for (const nome of ['db', 'provisionar', 'migrate', 'api-alagamento', 'api-qualidade-ar', 'api-transito', 'cache', 'fila', 'worker-alertas', 'cliente-web', 'gateway']) assert.ok(c.services[nome], nome)
  for (const nome of ['db', 'api-alagamento', 'api-qualidade-ar', 'api-transito', 'cache', 'fila', 'worker-alertas', 'gateway']) assert.ok(c.services[nome].healthcheck, nome)
  assert.ok(Object.hasOwn(c.volumes, 'aps-db-data')); assert.ok(Object.hasOwn(c.volumes, 'aps-fila-data'))
  assert.equal(c.services.migrate.depends_on.provisionar.condition, 'service_completed_successfully')
  for (const nome of ['api-alagamento', 'api-qualidade-ar', 'api-transito']) {
    assert.equal(c.services[nome].environment.REDIS_URL, 'redis://cache:6379')
    assert.equal(c.services[nome].environment.ALERTAS_URL, 'http://worker-alertas:3004')
    assert.equal(c.services[nome].environment.POSTGRES_PASSWORD, undefined)
  }
  assert.equal(c.services['worker-alertas'].environment.POSTGRES_PASSWORD, undefined)
  assert.match(c.services.fila.environment.RABBITMQ_NODENAME, /^rabbit@fila$/)
})
