// Só lê variáveis da sessão. Não abre .env, kubeconfig ou Secret existente.
import { mkdir, writeFile, access } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const destino = new URL('../../k8s/', import.meta.url)
const servicos = [
  ['alagamento', 'alagamento', 'ALAGAMENTO'],
  ['qualidade-ar', 'qualidade_ar', 'QUALIDADE_AR'],
  ['transito', 'transito', 'TRANSITO'],
  ['alertas', 'alertas', 'ALERTAS']
]

export function montarSecrets(env) {
  function senha(chave) {
    const valor = env[chave]
    if (typeof valor !== 'string' || valor.length < 12) throw new Error('Configure ' + chave + ' com ao menos 12 caracteres.')
    return valor
  }
  function url(usuario, password, schema) {
    const u = new URL('postgresql://banco:5432/aps')
    const host = env.ISOLAMENTO_DB_HOST ?? 'banco'
    if (!/^[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?$/.test(host)) throw new Error('ISOLAMENTO_DB_HOST invalido; use somente o nome DNS.')
    u.hostname = host
    u.pathname = '/' + encodeURIComponent(env.POSTGRES_DB ?? 'aps')
    u.username = encodeURIComponent(usuario)
    u.password = encodeURIComponent(password)
    for (const [k, v] of Object.entries({ schema, connection_limit: '5', pool_timeout: '3', connect_timeout: '2' })) u.searchParams.set(k, v)
    return u.toString()
  }
  const migracao = senha('MIGRATION_DB_PASSWORD')
  const arquivos = servicos.map(([nome, schema, chave]) => ({
    nome: '02-' + nome + '-secret.local.yaml', secret: 'aps-db-' + nome,
    data: { DATABASE_URL: url('aps_' + schema, senha(chave + '_DB_PASSWORD'), schema) }
  }))
  arquivos.push({
    nome: '02-migracao-secret.local.yaml', secret: 'aps-db-migracao',
    data: Object.fromEntries(servicos.map(([, schema, chave]) => ['MIGRATION_DATABASE_URL_' + chave, url('aps_migracao', migracao, schema)]))
  })
  return arquivos
}

export async function gravarSecrets(arquivos, pasta = destino) {
  await mkdir(pasta, { recursive: true })
  // Conferir todos antes de começar: não completar um conjunto sobre credenciais existentes.
  for (const a of arquivos) {
    try {
      await access(new URL(a.nome, pasta))
      throw new Error('Arquivo existente; credenciais preservadas. Revise a atualizacao explicitamente.')
    } catch (e) { if (e.code !== 'ENOENT') throw e }
  }
  for (const a of arquivos) {
    const secret = { apiVersion: 'v1', kind: 'Secret', metadata: { name: a.secret, namespace: 'aps' }, type: 'Opaque', stringData: a.data }
    await writeFile(new URL(a.nome, pasta), JSON.stringify(secret, null, 2) + '\n', { mode: 0o600, flag: 'wx' })
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const main = async () => {
    const arquivos = montarSecrets(process.env)
    await gravarSecrets(arquivos)
    for (const a of arquivos) console.log('Criado ' + a.nome + '; valores nao exibidos.')
  }
  main().catch(error => { console.error(error.message); process.exitCode = 1 })
}
