// Preparação automática apenas para banco vazio. Nunca carrega arquivos .env.
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { PrismaClient } from '../../node_modules/.prisma/client/index.js'
import { provisionar, SERVICOS } from './isolamento.mjs'

const papeis = ['aps_migracao', ...SERVICOS.map(s => s.papel)]
const varsSenha = ['MIGRATION_DB_PASSWORD', 'ALAGAMENTO_DB_PASSWORD', 'QUALIDADE_AR_DB_PASSWORD', 'TRANSITO_DB_PASSWORD', 'ALERTAS_DB_PASSWORD']

export async function prepararBanco(db, senhas, legadoMigrado = false) {
  return db.$transaction(async tx => {
    await tx.$queryRawUnsafe('SELECT true AS locked FROM pg_advisory_xact_lock(20261206)')
    const publicas = await tx.$queryRawUnsafe("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    if (publicas.length && !legadoMigrado) throw new Error('BANCO_LEGADO: seguir docs/isolamento-dados.md antes de habilitar COMPOSE_LEGADO_MIGRADO=1.')
    const schemas = await tx.$queryRawUnsafe(`SELECT nspname AS nome, pg_get_userbyid(nspowner) AS dono FROM pg_namespace WHERE nspname IN ('alagamento','qualidade_ar','transito','alertas')`)
    const roles = await tx.$queryRawUnsafe(`SELECT rolname AS nome,
      (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls OR NOT rolcanlogin
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)) AS inseguro
      FROM pg_roles r WHERE rolname IN ('aps_migracao','aps_alagamento','aps_qualidade_ar','aps_transito','aps_alertas')`)
    if (!schemas.length && !roles.length && !publicas.length) {
      await provisionar(tx, senhas)
      return 'criado'
    }
    if (schemas.length !== 4 || roles.length !== 5) throw new Error('PREPARACAO_PARCIAL: revisar roles/schemas manualmente; nenhuma senha foi trocada.')
    if (schemas.some(s => s.dono !== 'aps_migracao') || roles.some(r => r.inseguro)) throw new Error('PRIVILEGIOS_INVALIDOS: revisar ownership e roles antes de iniciar os servicos.')
    const donos = await tx.$queryRawUnsafe(`SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner WHERE r.rolname IN ('aps_alagamento','aps_qualidade_ar','aps_transito','aps_alertas')
      UNION ALL SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE r.rolname IN ('aps_alagamento','aps_qualidade_ar','aps_transito','aps_alertas')
      UNION ALL SELECT 1 FROM pg_namespace n JOIN pg_roles r ON r.oid = n.nspowner WHERE r.rolname IN ('aps_alagamento','aps_qualidade_ar','aps_transito','aps_alertas')`)
    if (donos.length) throw new Error('PRIVILEGIOS_INVALIDOS: runtime nao pode ser proprietario de objetos ou bancos.')
    // Reutilização é somente leitura: senhas e dados existentes permanecem intactos.
    return 'existente'
  }, { timeout: 60000 })
}

export function configuracao(env) {
  if (!['0', '1'].includes(env.COMPOSE_LEGADO_MIGRADO ?? '0')) throw new Error('COMPOSE_LEGADO_MIGRADO deve ser 0 ou 1.')
  const senhas = Object.fromEntries(papeis.map((p, i) => {
    const senha = env[varsSenha[i]]
    if (typeof senha !== 'string' || senha.length < 12) throw new Error('Configure as cinco senhas com ao menos 12 caracteres.')
    return [p, senha]
  }))
  if (!env.POSTGRES_USER || !env.POSTGRES_PASSWORD || !env.POSTGRES_DB) throw new Error('Configure o administrador existente do PostgreSQL.')
  if (papeis.includes(env.POSTGRES_USER)) throw new Error('Administrador deve ser diferente dos cinco usuarios de servico/migration.')
  const admin = new URL('postgresql://db:5432/aps?schema=public')
  admin.username = encodeURIComponent(env.POSTGRES_USER); admin.password = encodeURIComponent(env.POSTGRES_PASSWORD); admin.pathname = '/' + encodeURIComponent(env.POSTGRES_DB)
  const conexoes = SERVICOS.flatMap(s => ['MIGRATION', 'RUNTIME'].map(modo => {
    const key = modo + '_DATABASE_URL_' + s.schema.toUpperCase()
    let u
    try { u = new URL(env[key]) } catch { throw new Error('Configure as URLs internas de migration/runtime.') }
    const papel = modo === 'MIGRATION' ? 'aps_migracao' : s.papel
    if (!['postgres:', 'postgresql:'].includes(u.protocol) || decodeURIComponent(u.username) !== papel || u.searchParams.get('schema') !== s.schema) throw new Error('Usuario/schema de migration/runtime incorreto.')
    if (decodeURIComponent(u.password) !== senhas[papel]) throw new Error('Senha das URLs deve corresponder a variavel do respectivo usuario.')
    if (u.hostname !== 'db' || (u.port || '5432') !== '5432' || decodeURIComponent(u.pathname.slice(1)) !== env.POSTGRES_DB) throw new Error('URLs do Compose devem apontar para o banco db:5432 configurado.')
    return { ...s, url: u.toString() }
  }))
  return { senhas, admin: admin.toString(), conexoes, legadoMigrado: env.COMPOSE_LEGADO_MIGRADO === '1' }
}

async function main() {
  const config = configuracao(process.env)
  const db = new PrismaClient({ datasources: { db: { url: config.admin } } })
  try {
    const modo = await prepararBanco(db, config.senhas, config.legadoMigrado)
    // Conferir login antes de liberar migrations; não corrigir senha divergente automaticamente.
    for (const s of config.conexoes) {
      const client = new PrismaClient({ datasources: { db: { url: s.url } } })
      try { await client.$queryRawUnsafe('SELECT 1') }
      catch { throw new Error('CONEXAO_SERVICO: confira as URLs; credenciais existentes nao foram alteradas.') }
      finally { await client.$disconnect() }
    }
    console.log(`Preparacao Compose: banco ${modo}; credenciais nao exibidas.`)
  } finally { await db.$disconnect() }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => {
    const conhecidos = ['BANCO_LEGADO:', 'PREPARACAO_PARCIAL:', 'PRIVILEGIOS_INVALIDOS:', 'CONEXAO_SERVICO:']
    console.error(conhecidos.some(c => error.message.startsWith(c)) ? error.message : 'Preparacao Compose nao concluida; confira configuracao e banco no ambiente protegido.')
    process.exitCode = 1
  })
}
