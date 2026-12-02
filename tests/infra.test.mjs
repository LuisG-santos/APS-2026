import assert from 'node:assert/strict'
import { test } from 'node:test'
import { mkdtemp, readFile, readdir, rm, stat, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { pathToFileURL } from 'node:url'
import { spawnSync } from 'node:child_process'
import { loadAll, load } from 'js-yaml'
import { carregarPublicos, validarManifestos } from '../scripts/k8s/validar.mjs'
import { montarSecrets, gravarSecrets } from '../scripts/k8s/gerar-secret-isolamento.mjs'

function ambiente() {
  return Object.fromEntries(['MIGRATION','ALAGAMENTO','QUALIDADE_AR','TRANSITO','ALERTAS'].map((k,i) => [k + '_DB_PASSWORD', `sintetica-${i}-%23%@:/#?+= ç`]))
}
async function temporario(t) {
  const p = await mkdtemp(path.join(tmpdir(), 'aps-infra-'))
  t.after(() => rm(p, { recursive: true, force: true }))
  return p
}

test('infra: manifestos publicos coerentes, sem abrir Secrets locais', async () => {
  const { arquivos, recursos } = await carregarPublicos()
  assert.equal(arquivos.length, 14)
  assert.ok(arquivos.every(p => !p.includes('.local.')))
  assert.deepEqual(validarManifestos(recursos).erros, [])
  const build = await readFile(new URL('../scripts/k8s/build-imagens.ps1', import.meta.url), 'utf8')
  for (const nome of ['aps-alagamento','aps-qualidade-ar','aps-transito','aps-worker','aps-migrate']) assert.ok(build.includes(`${nome}:app06-v1`))
})
test('infra: detecta recursos ausentes, SQL cruzado, tag mutavel, rota e HPA incorretos', async () => {
  const { recursos } = await carregarPublicos()
  const defeitos = [
    r => { delete r.find(x => x.metadata.name === 'api-alagamento' && x.kind === 'Deployment').spec.template.spec.initContainers[0].resources },
    r => { r.find(x => x.metadata.name === 'api-transito' && x.kind === 'Deployment').spec.template.spec.containers[0].env.find(e => e.name === 'DATABASE_URL').valueFrom.secretKeyRef.name = 'aps-db-qualidade-ar' },
    r => { r.find(x => x.metadata.name === 'cache' && x.kind === 'Deployment').spec.template.spec.containers[0].image = 'redis:latest' },
    r => { r.find(x => x.kind === 'HorizontalPodAutoscaler').spec.maxReplicas = 3 },
    r => { r.find(x => x.kind === 'Ingress').spec.rules[0].http.paths.pop() },
    r => { r.find(x => x.metadata.name === 'worker-alertas' && x.kind === 'Deployment').spec.template.spec.containers[0].env.push({name:'POSTGRES_PASSWORD',value:'sintetico'}) }
  ]
  for (const defeito of defeitos) {
    const copia = structuredClone(recursos); defeito(copia)
    assert.ok(validarManifestos(copia).erros.length > 0)
  }
})
test('infra: cinco Secrets exclusivos com codificacao reversivel, schemas e privilegios separados', () => {
  const env = ambiente(), arquivos = montarSecrets(env)
  assert.equal(arquivos.length, 5)
  for (const a of arquivos) for (const [key, valor] of Object.entries(a.data)) {
    const u = new URL(valor), migracao = a.secret === 'aps-db-migracao'
    const schema = u.searchParams.get('schema'), chave = (migracao ? 'MIGRATION' : schema.toUpperCase()) + '_DB_PASSWORD'
    assert.equal(decodeURIComponent(u.password), env[chave])
    assert.equal(decodeURIComponent(u.username), migracao ? 'aps_migracao' : 'aps_' + schema)
    assert.equal(u.hostname, 'banco'); assert.equal(u.port, '5432')
    assert.equal(u.searchParams.get('connection_limit'), '5')
    assert.equal(key, migracao ? 'MIGRATION_DATABASE_URL_' + schema.toUpperCase() : 'DATABASE_URL')
    assert.equal(a.secret, migracao ? 'aps-db-migracao' : 'aps-db-' + schema.replace('_','-'))
  }
  assert.throws(() => montarSecrets({ ...env, ALERTAS_DB_PASSWORD: 'curta' }), /ALERTAS_DB_PASSWORD/)
  assert.throws(() => montarSecrets({ ...env, ISOLAMENTO_DB_HOST: 'banco/outro' }), /HOST invalido/)
})
test('infra: gravacao privada nao sobrescreve nem completa conjunto existente', async t => {
  const p = await temporario(t), pasta = pathToFileURL(p + path.sep)
  const arquivos = montarSecrets(ambiente())
  await writeFile(path.join(p, arquivos.at(-1).nome), 'sentinela sintética', { mode: 0o600 })
  await assert.rejects(gravarSecrets(arquivos, pasta), /existente/)
  assert.equal((await readdir(p)).length, 1)
  assert.equal(await readFile(path.join(p, arquivos.at(-1).nome), 'utf8'), 'sentinela sintética')
  await rm(path.join(p, arquivos.at(-1).nome))
  await gravarSecrets(arquivos, pasta)
  for (const a of arquivos) {
    const f = path.join(p, a.nome), s = JSON.parse(await readFile(f, 'utf8'))
    assert.equal(s.metadata.name, a.secret); assert.equal(s.type, 'Opaque')
    if (process.platform !== 'win32') assert.equal((await stat(f)).mode & 0o777, 0o600)
  }
  await assert.rejects(gravarSecrets(arquivos, pasta), /existente/)
})
test('infra: exemplos fornecem apenas as chaves de Secret exigidas pelos manifestos', async () => {
  const { recursos } = await carregarPublicos()
  const exemplos = []
  for (const nome of ['secret.example.yaml','secret-fila.example.yaml','secret-isolamento.example.yaml']) exemplos.push(...loadAll(await readFile(new URL('../scripts/k8s/' + nome, import.meta.url), 'utf8')))
  assert.deepEqual(Object.keys(exemplos.find(r => r.metadata.name === 'aps-db').stringData).sort(), ['POSTGRES_PASSWORD','POSTGRES_USER'])
  const porNome = new Map(exemplos.map(s => [s.metadata.name, s.stringData]))
  for (const w of recursos.filter(r => ['Deployment','StatefulSet','Job'].includes(r.kind))) {
    const p = w.spec.template.spec
    for (const c of [...(p.initContainers ?? []), ...p.containers]) for (const e of c.env ?? []) {
      const ref = e.valueFrom?.secretKeyRef
      if (ref) assert.ok(Object.hasOwn(porNome.get(ref.name) ?? {}, ref.key), `${ref.name}/${ref.key}`)
    }
  }
  const compose = load(await readFile(new URL('../docker-compose.yml', import.meta.url), 'utf8'))
  for (const r of recursos.filter(r => ['Deployment','Job'].includes(r.kind) && r.metadata.name !== 'metrics-server')) for (const c of r.spec.template.spec.containers) if (c.image.startsWith('aps-')) assert.ok(Object.values(compose.services).some(s => s.image === c.image))
})
const ps = process.platform === 'win32' ? 'powershell' : 'pwsh'
const temPs = spawnSync(ps, ['-NoProfile', '-Command', '$PSVersionTable.PSVersion.ToString()'], { encoding: 'utf8' }).status === 0

test('infra: PowerShell aceita exemplo novo, gera so administrador e preserva arquivo existente', { skip: !temPs && 'PowerShell indisponivel' }, async t => {
  const p = await temporario(t), envfile = path.join(p,'sintetico.env'), output = path.join(p,'secret.json')
  await writeFile(envfile, 'POSTGRES_USER=administrador_sintetico\nPOSTGRES_PASSWORD=senha-sintetica-de-teste\nPOSTGRES_DB=aps\n' + Object.entries(ambiente()).map(([k]) => `${k}=sintetica-longa-para-teste`).join('\n'))
  const cmd = ['-NoProfile','-File',new URL('../scripts/k8s/gerar-secret.ps1', import.meta.url).pathname,'-EnvFile',envfile,'-OutputFile',output]
  const r = spawnSync(ps, cmd, { encoding: 'utf8' })
  assert.equal(r.status, 0, 'Geracao administrativa sintetica deve concluir')
  assert.ok(!r.stdout.includes('senha-sintetica'))
  const texto = await readFile(output,'utf8'), secret = JSON.parse(texto)
  assert.deepEqual(Object.keys(secret.data).sort(), ['POSTGRES_PASSWORD','POSTGRES_USER'])
  assert.equal(Buffer.from(secret.data.POSTGRES_USER,'base64').toString(),'administrador_sintetico')
  assert.equal(Buffer.from(secret.data.POSTGRES_PASSWORD,'base64').toString(),'senha-sintetica-de-teste')
  if (process.platform !== 'win32') assert.equal((await stat(output)).mode & 0o777,0o600)
  assert.notEqual(spawnSync(ps,cmd,{encoding:'utf8'}).status,0)
  assert.equal(await readFile(output,'utf8'),texto)
})
