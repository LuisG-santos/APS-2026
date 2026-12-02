// Validação offline dos manifestos públicos. Nunca abre *.local.yaml ou kubeconfig.
import { readdir, readFile } from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { loadAll } from 'js-yaml'

const root = fileURLToPath(new URL('../../', import.meta.url))
export async function carregarPublicos() {
  const arquivos = (await readdir(path.join(root, 'k8s'))).filter(n => /^\d{2}-[a-z0-9-]+\.yaml$/.test(n)).sort()
  const recursos = []
  for (const arquivo of arquivos) for (const r of loadAll(await readFile(path.join(root, 'k8s', arquivo), 'utf8'))) if (r) recursos.push(r)
  return { arquivos, recursos }
}

function cpu(v) { return typeof v === 'string' && v.endsWith('m') ? Number(v.slice(0, -1)) / 1000 : Number(v) }
function memoria(v) {
  const m = String(v).match(/^(\d+(?:\.\d+)?)(Ki|Mi|Gi)?$/)
  return m ? Number(m[1]) * ({ Ki: 1024, Mi: 1048576, Gi: 1073741824 }[m[2]] ?? 1) : NaN
}
export function validarManifestos(recursos) {
  const erros = []
  const exigir = (ok, texto) => { if (!ok) erros.push(texto) }
  const achar = (kind, nome) => recursos.find(r => r.kind === kind && r.metadata.name === nome)
  const workloads = recursos.filter(r => ['Deployment', 'StatefulSet', 'Job'].includes(r.kind))
  const imagens = new Set()
  for (const w of workloads) {
    const pod = w.spec.template.spec
    exigir(w.metadata.namespace === (w.metadata.name === 'metrics-server' ? 'kube-system' : 'aps'), `Namespace: ${w.metadata.name}`)
    if (w.kind === 'Deployment') exigir(w.spec.strategy?.type === 'RollingUpdate' && w.spec.strategy.rollingUpdate, `RollingUpdate: ${w.metadata.name}`)
    for (const [init, lista] of [[true, pod.initContainers ?? []], [false, pod.containers ?? []]]) for (const c of lista) {
      const ref = w.metadata.name + '/' + c.name
      imagens.add(c.image)
      exigir(typeof c.image === 'string' && (/@sha256:[a-f0-9]{64}$/.test(c.image) || /:[a-zA-Z0-9][a-zA-Z0-9_.-]*$/.test(c.image) && !c.image.endsWith(':latest')), `Imagem fixa: ${ref}`)
      for (const [nome, converter] of [['cpu', cpu], ['memory', memoria]]) {
        const req = converter(c.resources?.requests?.[nome]), lim = converter(c.resources?.limits?.[nome])
        exigir(Number.isFinite(req) && req > 0 && Number.isFinite(lim) && lim >= req, `Recursos ${nome}: ${ref}`)
      }
      if (!init && w.kind !== 'Job') {
        exigir(c.livenessProbe && c.readinessProbe, `Probes: ${ref}`)
        exigir(JSON.stringify(c.livenessProbe) !== JSON.stringify(c.readinessProbe), `Probes distintas: ${ref}`)
      }
      const sec = { ...pod.securityContext, ...c.securityContext }
      if (c.image?.startsWith('aps-')) exigir(sec.runAsNonRoot === true && sec.runAsUser === 1000 && c.securityContext?.allowPrivilegeEscalation === false, `Runtime nao-root: ${ref}`)
      // Nenhum processo da aplicacao recebe o Secret administrativo.
      exigir(!(c.envFrom ?? []).some(e => e.secretRef?.name === 'aps-db'), `Secret administrativo em envFrom: ${ref}`)
      if (w.metadata.name !== 'banco') exigir(!(c.env ?? []).some(e => e.valueFrom?.secretKeyRef?.name === 'aps-db'), `Secret administrativo fora do banco: ${ref}`)
      for (const e of c.env ?? []) if (/DATABASE_URL|PASSWORD|RABBITMQ_URL/.test(e.name)) exigir(e.value === undefined && e.valueFrom?.secretKeyRef, `Credencial deve usar secretKeyRef: ${ref}/${e.name}`)
    }
  }
  const dominios = [['api-alagamento','alagamento'], ['api-qualidade-ar','qualidade-ar'], ['api-transito','transito'], ['worker-alertas','alertas']]
  const composeImages = ['aps-alagamento','aps-qualidade-ar','aps-transito','aps-worker']
  for (const [i, [nome, dominio]] of dominios.entries()) {
    const w = achar('Deployment', nome), p = w?.spec.template.spec
    exigir(Boolean(p), `Deployment: ${nome}`)
    if (!p) continue
    const c = p.containers[0], init = p.initContainers?.[0]
    exigir(c.image === composeImages[i] + ':app06-v1' && init?.image === 'aps-migrate:app06-v1', `Tag de release: ${nome}`)
    exigir(c.env?.some(e => e.name === 'APP_VERSION' && e.value === 'app06-v1'), `X-Versao: ${nome}`)
    for (const t of [c, init].filter(Boolean)) exigir(t.env?.find(e => e.name === 'DATABASE_URL')?.valueFrom?.secretKeyRef?.name === 'aps-db-' + dominio, `SQL isolado: ${nome}`)
    exigir(c.livenessProbe?.httpGet?.path === '/health/live' && c.readinessProbe?.httpGet?.path === '/health/ready', `Probes da aplicacao: ${nome}`)
    exigir(init?.args?.some(a => a.includes('status ' + dominio)), `Migration do dominio: ${nome}`)
    const service = achar('Service', nome)
    exigir(service?.spec.selector?.app === w.spec.template.metadata.labels.app, `Service/selector: ${nome}`)
    if (i === 3) { exigir(w.spec.replicas === 1, 'Worker com uma replica'); continue }
    const hpa = achar('HorizontalPodAutoscaler', nome)
    exigir(hpa?.spec.scaleTargetRef.name === nome && hpa.spec.minReplicas === 2 && hpa.spec.maxReplicas === 10, `HPA 2-10: ${nome}`)
    exigir(hpa?.spec.metrics?.some(m => m.resource?.name === 'cpu' && m.resource.target?.type === 'Utilization' && m.resource.target.averageUtilization === 60), `HPA CPU: ${nome}`)
  }
  const job = achar('Job', 'aps-migrate-app06-v1')
  exigir(job?.spec.template.spec.containers[0].image === 'aps-migrate:app06-v1', 'Job da release')
  const migrationEnv = job?.spec.template.spec.containers[0].env ?? []
  for (const d of ['ALAGAMENTO','QUALIDADE_AR','TRANSITO','ALERTAS']) exigir(migrationEnv.some(e => e.name === 'MIGRATION_DATABASE_URL_' + d && e.valueFrom?.secretKeyRef?.name === 'aps-db-migracao'), `Migration isolada: ${d}`)
  for (const nome of ['banco', 'fila']) {
    const w = achar('StatefulSet', nome)
    exigir(w?.spec.replicas === 1 && w.spec.volumeClaimTemplates?.some(v => v.metadata.name === 'dados'), `PVC: ${nome}`)
    exigir(w?.spec.persistentVolumeClaimRetentionPolicy?.whenDeleted === 'Retain' && w.spec.persistentVolumeClaimRetentionPolicy.whenScaled === 'Retain', `Retencao de volume: ${nome}`)
  }
  const paths = achar('Ingress', 'aps')?.spec.rules?.flatMap(r => r.http.paths) ?? []
  for (const [rota, servico] of [['/alagamento','api-alagamento'],['/qualidade-ar','api-qualidade-ar'],['/transito','api-transito'],['/','cliente-web']]) exigir(paths.some(p => p.path === rota && p.backend.service.name === servico), `Ingress: ${rota}`)
  exigir(achar('APIService', 'v1beta1.metrics.k8s.io')?.spec.service.name === 'metrics-server' && achar('Deployment', 'metrics-server'), 'API de metricas e metrics-server')
  exigir(achar('ConfigMap', 'aps-config')?.data.ALERTAS_URL === 'http://worker-alertas:3004', 'HTTP interno de alertas')
  exigir(!recursos.some(r => r.kind === 'Secret'), 'Pasta publica nao deve conter Secret com valores')
  return { erros, workloads: workloads.length, imagens: [...imagens].sort() }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const { arquivos, recursos } = await carregarPublicos()
    const resultado = validarManifestos(recursos)
    // Somente nomes do indice. Nunca ler o conteudo de um arquivo privado rastreado.
    const rastreados = execFileSync('git', ['ls-files', '-z'], { cwd: root, encoding: 'utf8' }).split('\0').filter(Boolean)
    for (const p of rastreados) if (/(?:^|\/)\.env(?:\.|$)/.test(p) && !['.env.example','.env.k8s.example'].includes(path.basename(p)) || /\.local\.ya?ml$/.test(p) || /(?:^|\/)kubeconfig(?:\.|$)/.test(p)) resultado.erros.push('Arquivo privado no indice: ' + p)
    if (resultado.erros.length) { for (const e of resultado.erros) console.error(e); process.exitCode = 1 }
    else console.log(JSON.stringify({ status: 'aprovado', arquivos: arquivos.length, recursos: recursos.length, ...resultado }, null, 2))
  } catch { console.error('Validacao publica nao concluida; revise os manifestos e o indice Git.'); process.exitCode = 1 }
}
