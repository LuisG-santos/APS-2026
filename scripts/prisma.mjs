// Executa Prisma sem procurar .env real na raiz ou no diretório dos schemas.
import { spawnSync } from 'node:child_process'
import { cp, mkdtemp, readFile, rm, symlink, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const root = fileURLToPath(new URL('../', import.meta.url))
export const schemas = { alagamento: 'alagamento', 'qualidade-ar': 'qualidade_ar', transito: 'transito', alertas: 'alertas' }
export async function executarPrisma(operacao, alvo = 'all') {
  if (!['generate', 'validate', 'migrate', 'status'].includes(operacao)) throw new Error('Use generate, validate, migrate ou status.')
  if (operacao === 'status' && alvo === 'all') throw new Error('Status exige o schema do servico.')
  const alvos = alvo === 'all' ? [...Object.keys(schemas), ...(['migrate', 'status'].includes(operacao) ? [] : ['legacy'])] : [alvo]
  for (const nome of alvos) {
    if (nome !== 'legacy' && !(nome in schemas)) throw new Error('Schema desconhecido.')
    const pasta = await mkdtemp(path.join(tmpdir(), 'aps-prisma-'))
    try {
      await writeFile(path.join(pasta, 'package.json'), JSON.stringify({ name: 'aps-prisma-local', private: true }))
      await symlink(path.join(root, 'node_modules'), path.join(pasta, 'node_modules'), 'dir')
      const fonte = path.join(root, nome === 'legacy' ? 'prisma' : `prisma/${nome}`)
      let schema = await readFile(path.join(fonte, 'schema.prisma'), 'utf8')
      const output = path.join(root, nome === 'legacy' ? 'node_modules/.prisma/client' : `generated/prisma/${nome}`)
      schema = schema.replace(/\s*output\s*=\s*"[^"]*"/, '')
        .replace('provider = "prisma-client-js"', `provider = "prisma-client-js"\n  output = ${JSON.stringify(output)}`)
      await writeFile(path.join(pasta, 'schema.prisma'), schema)
      let url = `postgresql://exemplo:exemplo@127.0.0.1:1/aps?schema=${schemas[nome] ?? 'public'}`
      if (['migrate', 'status'].includes(operacao)) {
        const chave = operacao === 'status' ? 'DATABASE_URL' : nome === 'legacy' ? 'LEGACY_MIGRATION_DATABASE_URL' : `MIGRATION_DATABASE_URL_${schemas[nome].toUpperCase()}`
        url = process.env[chave]
        if (!url) throw new Error(`Configure ${chave} no ambiente; nao usamos credencial de runtime para migrations.`)
        const parsed = new URL(url)
        if ((parsed.searchParams.get('schema') ?? 'public') !== (schemas[nome] ?? 'public')) throw new Error(`Schema incorreto em ${chave}.`)
        if (operacao === 'migrate' && nome !== 'legacy' && decodeURIComponent(parsed.username) !== 'aps_migracao') throw new Error('Migrations exigem o papel aps_migracao.')
        await cp(path.join(fonte, 'migrations'), path.join(pasta, 'migrations'), { recursive: true })
      }
      const args = operacao === 'migrate' ? ['migrate', 'deploy'] : operacao === 'status' ? ['migrate', 'status'] : [operacao]
      const result = spawnSync(process.execPath, [path.join(root, 'node_modules/prisma/build/index.js'), ...args, '--schema', path.join(pasta, 'schema.prisma')], {
        cwd: pasta, env: { ...process.env, DATABASE_URL: url, PRISMA_GENERATE_SKIP_AUTOINSTALL: '1' }, encoding: 'utf8'
      })
      // Saída de migrations pode conter endereços de conexão. Não imprimir stderr/URL.
      if (result.error || result.status !== 0) {
        if (!['migrate', 'status'].includes(operacao)) process.stderr.write(result.stderr ?? '')
        else {
          const senha = decodeURIComponent(new URL(url).password)
          let diagnostico = (result.stderr || result.stdout || 'CLI indisponivel').split(url).join('[conexao omitida]')
            .replace(/postgres(?:ql)?:\/\/[^\s"']+/g, '[conexao omitida]')
          if (senha) diagnostico = diagnostico.split(senha).join('[senha omitida]')
          process.stderr.write(diagnostico)
        }
        throw new Error(`Prisma ${operacao} falhou para ${nome}.`)
      }
      if (operacao === 'migrate' && nome !== 'legacy') {
        const { PrismaClient } = await import('../node_modules/.prisma/client/index.js')
        const { aplicarGrants } = await import('./banco/isolamento.mjs')
        const db = new PrismaClient({ datasources: { db: { url } } })
        try { await aplicarGrants(db, schemas[nome]) } finally { await db.$disconnect() }
      }
      console.log(`Prisma ${operacao}: ${nome} OK`)
    } finally { await rm(pasta, { recursive: true, force: true }) }
  }
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  executarPrisma(process.argv[2], process.argv[3]).catch(error => { console.error(error.message); process.exitCode = 1 })
}
