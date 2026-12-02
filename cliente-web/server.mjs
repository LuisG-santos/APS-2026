import { createServer } from 'node:http'
import { access, readFile } from 'node:fs/promises'
import { hostname } from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const publicos = new Map([
  ['/', ['index.html', 'text/html; charset=utf-8']],
  ['/styles.css', ['styles.css', 'text/css; charset=utf-8']],
  ['/app.mjs', ['app.mjs', 'text/javascript; charset=utf-8']]
])
const pasta = new URL('./public/', import.meta.url)

export function criarServidorCliente() {
  return createServer(async (req, res) => {
    res.setHeader('X-Pod', process.env.POD_NAME ?? hostname())
    res.setHeader('X-Versao', process.env.APP_VERSION ?? 'nao-informada')
    res.setHeader('X-Content-Type-Options', 'nosniff')
    res.setHeader('Cache-Control', 'no-cache')
    res.setHeader('Content-Security-Policy', "default-src 'self'; connect-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
    if (!['GET', 'HEAD'].includes(req.method)) { res.writeHead(405, { Allow: 'GET, HEAD' }); res.end(); return }
    let rota
    try { rota = new URL(req.url, 'http://localhost').pathname }
    catch { res.writeHead(400); res.end(); return }
    const json = (status, value) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(req.method === 'HEAD' ? undefined : JSON.stringify(value)) }
    if (rota === '/health/live') { json(200, { status: 'ok' }); return }
    if (rota === '/health/ready') {
      try { await Promise.all([...publicos.values()].map(([file]) => access(new URL(file, pasta)))); json(200, { status: 'ready' }) }
      catch { json(503, { status: 'unavailable' }) }
      return
    }
    const arquivo = publicos.get(rota)
    if (!arquivo) { res.writeHead(404); res.end('Recurso não encontrado'); return }
    try {
      const body = await readFile(new URL(arquivo[0], pasta))
      res.writeHead(200, { 'Content-Type': arquivo[1] }); res.end(req.method === 'HEAD' ? undefined : body)
    } catch { res.writeHead(500); res.end('Não foi possível carregar a página') }
  })
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.PORT ?? 8080)
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('PORT inválida')
  const server = criarServidorCliente()
  server.on('error', () => { console.error('Não foi possível iniciar o cliente; confira a porta.'); process.exitCode = 1 })
  server.listen(port, '0.0.0.0', () => console.log(`Cliente web na porta ${port}; utilize o gateway para consultar as APIs.`))
  for (const signal of ['SIGINT', 'SIGTERM']) process.once(signal, () => server.close())
}
