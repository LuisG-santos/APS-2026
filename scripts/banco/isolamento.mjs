// Operações administrativas explícitas. Nunca carrega .env nem imprime URLs/senhas.
import { readFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import path from 'node:path'
import { PrismaClient } from '../../node_modules/.prisma/client/index.js'

export const DOMINIOS = [
  { schema: 'alagamento', papel: 'aps_alagamento', dominio: 'ALAGAMENTO', sensor: 'SensorAlagamento', leitura: 'Alagamento', tipo: 'TipoSensorAlagamento' },
  { schema: 'qualidade_ar', papel: 'aps_qualidade_ar', dominio: 'QUALIDADE_AR', sensor: 'SensorQualidadeAr', leitura: 'QualidadeAr', tipo: 'TipoSensorQualidadeAr' },
  { schema: 'transito', papel: 'aps_transito', dominio: 'TRANSITO', sensor: 'SensorTransito', leitura: 'Transito', tipo: 'TipoSensorTransito' }
]
export const SERVICOS = [...DOMINIOS, { schema: 'alertas', papel: 'aps_alertas' }]
const leituras = {
  Alagamento: ['id', 'sensorId', 'timestamp', 'nivelCorregoCm', 'chuvaAcumuladaMm', 'nivelAguaViaCm', 'createdAt'],
  QualidadeAr: ['id', 'sensorId', 'timestamp', 'mp25', 'co', 'no2', 'temperatura', 'createdAt'],
  Transito: ['id', 'sensorId', 'timestamp', 'posicao', 'velocidade', 'ocupacao', 'createdAt']
}
const sensorCols = ['id', 'nome', 'tipo', 'createdAt']
const tarefaCols = ['id', 'dominio', 'leituraId', 'sensorId', 'valor', 'timestamp', 'createdAt']
const alertaCols = ['id', 'dominio', 'leituraId', 'sensorId', 'valor', 'limite', 'timestamp', 'createdAt']
const tabela = (s, t) => `"${s}"."${t}"`
export const TRANSFERENCIAS = [...DOMINIOS.flatMap(d => [
  { schema: d.schema, tabela: d.sensor, cols: d.schema === 'qualidade_ar' ? [...sensorCols.slice(0, 3), 'estacao', 'createdAt'] : sensorCols, enums: { tipo: d.tipo } },
  { schema: d.schema, tabela: d.leitura, cols: leituras[d.leitura] },
  { schema: d.schema, tabela: 'TarefaAlerta', cols: tarefaCols, enums: { dominio: 'DominioAlerta' }, dominio: d.dominio }
]), { schema: 'alertas', tabela: 'Alerta', cols: alertaCols, enums: { dominio: 'DominioAlerta' } }]
const publicas = [...new Set(TRANSFERENCIAS.map(t => t.tabela))]
function nomes(cols) { return cols.map(c => `"${c}"`).join(', ') }
function filtro(t) { return t.dominio ? ` WHERE "dominio"::text = '${t.dominio}'` : '' }
function colunas(t, destino) {
  return t.cols.map(c => t.enums?.[c] ? `"${c}"::text::"${destino}"."${t.enums[c]}"` : `"${c}"`).join(', ')
}
function projecao(t) { return t.cols.map(c => t.enums?.[c] ? `"${c}"::text AS "${c}"` : `"${c}"`).join(', ') }
async function count(db, name, where = '') { const [r] = await db.$queryRawUnsafe(`SELECT count(*)::int AS n FROM ${name}${where}`); return r.n }
async function sequence(db, name, origem) {
  const [max] = await db.$queryRawUnsafe(`SELECT MAX("id") AS id FROM ${name}`)
  let proximo = (max.id ?? 0) + 1, destino
  for (const table of [name, ...(origem ? [origem] : [])]) {
    const [ref] = await db.$queryRawUnsafe("SELECT pg_get_serial_sequence($1, 'id') AS nome", table)
    if (!ref.nome) throw new Error('Sequence ausente; revisar a estrutura antes de transferir dados.')
    // Nome qualificado/escapado vem do catálogo PostgreSQL, para uma tabela fixa da lista.
    const [estado] = await db.$queryRawUnsafe(`SELECT last_value, is_called FROM ${ref.nome}`)
    proximo = Math.max(proximo, Number(estado.last_value) + (estado.is_called ? 1 : 0))
    if (table === name) destino = ref.nome
  }
  // Preserva inclusive IDs já consumidos por transações revertidas/limpezas no legado.
  await db.$queryRawUnsafe('SELECT setval($1::regclass, $2::bigint, false)', destino, proximo)
}
export async function conferirCopia(db) {
  const registros = []
  for (const t of TRANSFERENCIAS) {
    const origem = tabela('public', t.tabela), destino = tabela(t.schema, t.tabela), cols = projecao(t)
    const antes = await count(db, origem, filtro(t)), depois = await count(db, destino)
    const [r] = await db.$queryRawUnsafe(`SELECT count(*)::int AS n FROM ((SELECT ${cols} FROM ${origem}${filtro(t)}) EXCEPT ALL (SELECT ${cols} FROM ${destino})) AS faltantes`)
    if (antes !== depois || r.n !== 0) throw new Error(`Conteudo divergente: ${t.schema}.${t.tabela}`)
    registros.push({ schema: t.schema, tabela: t.tabela, quantidade: depois, conteudoIgual: true })
  }
  return registros
}
export async function copiarLegado(db) {
  return db.$transaction(async tx => {
    // Bloqueia escritores antigos durante o snapshot; o operador já deve ter parado as aplicações.
    await tx.$executeRawUnsafe(`LOCK TABLE ${publicas.map(t => tabela('public', t)).join(', ')} IN SHARE MODE`)
    for (const t of TRANSFERENCIAS) {
      const destino = tabela(t.schema, t.tabela)
      if (await count(tx, destino)) throw new Error('Destino possui dados; nao sobrescrevemos uma tentativa anterior.')
      await tx.$executeRawUnsafe(`INSERT INTO ${destino} (${nomes(t.cols)}) SELECT ${colunas(t, t.schema)} FROM ${tabela('public', t.tabela)}${filtro(t)}`)
      await sequence(tx, destino, tabela('public', t.tabela))
    }
    return conferirCopia(tx)
  }, { timeout: 120000, isolationLevel: 'Serializable' })
}
export async function reverterParaLegado(db) {
  return db.$transaction(async tx => {
    await tx.$executeRawUnsafe(`LOCK TABLE ${publicas.map(t => tabela('public', t)).join(', ')} IN SHARE MODE`)
    for (const t of TRANSFERENCIAS.filter(t => t.tabela !== 'TarefaAlerta')) {
      const fonte = tabela(t.schema, t.tabela), destino = tabela('public', t.tabela)
      await tx.$executeRawUnsafe(`INSERT INTO ${destino} (${nomes(t.cols)}) SELECT ${colunas(t, 'public')} FROM ${fonte} ON CONFLICT ("id") DO NOTHING`)
      const cols = projecao(t)
      const [r] = await tx.$queryRawUnsafe(`SELECT count(*)::int AS n FROM ((SELECT ${cols} FROM ${fonte}) EXCEPT ALL (SELECT ${cols} FROM ${destino})) AS divergentes`)
      if (r.n) throw new Error('Conflito no retorno; reconciliar antes de reabrir o trafego.')
      await sequence(tx, destino, fonte)
    }
    // IDs das tarefas são locais; o retorno usa a chave de negócio e a sequência global.
    await sequence(tx, tabela('public', 'TarefaAlerta'))
    for (const d of DOMINIOS) {
      const cols = tarefaCols.filter(c => c !== 'id'), fonte = tabela(d.schema, 'TarefaAlerta')
      await tx.$executeRawUnsafe(`INSERT INTO "public"."TarefaAlerta" (${nomes(cols)})
        SELECT ${colunas({ cols, enums: { dominio: 'DominioAlerta' } }, 'public')} FROM ${fonte} AS local
        WHERE NOT EXISTS (SELECT 1 FROM "public"."TarefaAlerta" AS legado
          WHERE legado."dominio"::text = local."dominio"::text AND legado."leituraId" = local."leituraId")`)
    }
    return { leiturasEAlertasReconciliados: true, tarefasUnidasPorDominioELeitura: true }
  }, { timeout: 120000, isolationLevel: 'Serializable' })
}
export async function provisionar(db, senhas) {
  const papeis = ['aps_migracao', ...SERVICOS.map(s => s.papel)]
  for (const nome of papeis) {
    if (typeof senhas[nome] !== 'string' || senhas[nome].length < 12) throw new Error('Informe senhas novas de pelo menos 12 caracteres no ambiente.')
  }
  await db.$executeRawUnsafe('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
  for (const nome of papeis) {
    const roles = await db.$queryRawUnsafe('SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls FROM pg_roles WHERE rolname = $1', nome)
    if (roles.length && Object.values(roles[0]).some(Boolean)) throw new Error('Papel existente possui privilegios administrativos; revisar manualmente.')
    const membros = await db.$queryRawUnsafe('SELECT 1 FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member WHERE r.rolname = $1', nome)
    if (membros.length) throw new Error('Papel possui heranca; revisar antes de reutilizar.')
    if (nome !== 'aps_migracao') {
      const donos = await db.$queryRawUnsafe('SELECT 1 FROM pg_class c JOIN pg_roles r ON r.oid = c.relowner WHERE r.rolname = $1 UNION ALL SELECT 1 FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba WHERE r.rolname = $1', nome)
      if (donos.length) throw new Error('Papel de runtime possui objetos; revisar antes de reutilizar.')
    }
    if (!roles.length) await db.$executeRawUnsafe(`CREATE ROLE "${nome}" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS`)
    const senha = senhas[nome]
    const [r] = await db.$queryRawUnsafe("SELECT format('ALTER ROLE %I PASSWORD %L', $1::text, $2::text) AS sql", nome, senha)
    await db.$executeRawUnsafe(r.sql)
  }
  for (const s of SERVICOS) {
    const [existing] = await db.$queryRawUnsafe('SELECT pg_get_userbyid(nspowner) AS dono FROM pg_namespace WHERE nspname = $1', s.schema)
    if (existing && existing.dono !== 'aps_migracao') throw new Error('Schema existente pertence a outro papel; nao assumimos sua propriedade.')
    await db.$executeRawUnsafe(`CREATE SCHEMA IF NOT EXISTS "${s.schema}" AUTHORIZATION "aps_migracao"`)
    await db.$executeRawUnsafe(`REVOKE ALL ON SCHEMA "${s.schema}" FROM PUBLIC`)
    await db.$executeRawUnsafe(`GRANT USAGE ON SCHEMA "${s.schema}" TO "${s.papel}"`)
    // Futuras tabelas começam fechadas até a aplicação explícita de grants após a migration.
    await db.$executeRawUnsafe(`ALTER DEFAULT PRIVILEGES FOR ROLE aps_migracao IN SCHEMA "${s.schema}" REVOKE ALL ON TABLES FROM PUBLIC`)
    for (const name of publicas) {
      const [r] = await db.$queryRawUnsafe('SELECT to_regclass($1)::text AS tabela', tabela('public', name))
      if (r.tabela) await db.$executeRawUnsafe(`REVOKE ALL ON TABLE ${tabela('public', name)} FROM PUBLIC, "${s.papel}"`)
    }
  }
}
export async function aplicarGrants(db, apenas) {
  const servicos = apenas ? SERVICOS.filter(s => s.schema === apenas) : SERVICOS
  if (!servicos.length) throw new Error('Schema desconhecido')
  for (const s of servicos) {
    for (const outro of SERVICOS.filter(o => o.schema !== s.schema)) {
      await db.$executeRawUnsafe(`REVOKE ALL ON SCHEMA "${outro.schema}" FROM "${s.papel}"`)
    }
    const tables = await db.$queryRawUnsafe('SELECT tablename FROM pg_tables WHERE schemaname = $1', s.schema)
    for (const { tablename } of tables) {
      if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(tablename)) throw new Error('Tabela nao suportada pelo provisionamento')
      const name = tabela(s.schema, tablename)
      await db.$executeRawUnsafe(`REVOKE ALL ON TABLE ${name} FROM PUBLIC, "${s.papel}"`)
      const direitos = tablename === '_prisma_migrations' ? 'SELECT' : tablename === 'TarefaAlerta' ? 'SELECT, INSERT, UPDATE, DELETE' : s.schema === 'alertas' ? 'SELECT, INSERT, UPDATE' : 'SELECT, INSERT'
      await db.$executeRawUnsafe(`GRANT ${direitos} ON TABLE ${name} TO "${s.papel}"`)
    }
    await db.$executeRawUnsafe(`REVOKE ALL ON ALL SEQUENCES IN SCHEMA "${s.schema}" FROM PUBLIC`)
    await db.$executeRawUnsafe(`GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA "${s.schema}" TO "${s.papel}"`)
  }
}
async function main() {
  const [operacao, ...flags] = process.argv.slice(2)
  if (!['provisionar', 'grants', 'copiar-legado', 'conferir', 'reverter'].includes(operacao)) throw new Error('Use provisionar, grants, copiar-legado, conferir ou reverter.')
  if (operacao !== 'conferir' && !flags.includes('--manutencao-confirmada')) throw new Error('Confirme a janela com --manutencao-confirmada.')
  if (['copiar-legado', 'reverter'].includes(operacao) && !flags.includes('--backup-validado')) throw new Error('Confirme restauracao testada com --backup-validado.')
  const url = process.env.ADMIN_DATABASE_URL
  if (!url) throw new Error('Forneca ADMIN_DATABASE_URL pelo ambiente; nao lemos .env.')
  const db = new PrismaClient({ datasources: { db: { url } } })
  try {
    if (operacao === 'provisionar') {
      const senhas = { aps_migracao: process.env.MIGRATION_DB_PASSWORD, aps_alagamento: process.env.ALAGAMENTO_DB_PASSWORD,
        aps_qualidade_ar: process.env.QUALIDADE_AR_DB_PASSWORD, aps_transito: process.env.TRANSITO_DB_PASSWORD, aps_alertas: process.env.ALERTAS_DB_PASSWORD }
      await provisionar(db, senhas)
    } else if (operacao === 'grants') await aplicarGrants(db)
    else if (operacao === 'copiar-legado') console.log(JSON.stringify(await copiarLegado(db)))
    else if (operacao === 'reverter') console.log(JSON.stringify(await reverterParaLegado(db)))
    else console.log(JSON.stringify(await conferirCopia(db)))
    console.log('Operacao administrativa concluida; credenciais nao foram exibidas.')
  } finally { await db.$disconnect() }
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(() => { console.error('Operacao administrativa nao concluida. Confira precondicoes e diagnostico no ambiente protegido; nenhuma credencial foi exibida.'); process.exitCode = 1 })
}
