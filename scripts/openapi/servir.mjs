import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import swaggerUi from 'swagger-ui-dist'
import { nomesContratos, pastaContratos } from './validar.mjs'

export function criarServidorDocs() {
  // Lista fechada: o servidor não expõe a raiz do repositório nem arquivos de ambiente.
  const arquivos = new Map([
    ['/', [new URL('index.html', pastaContratos), 'text/html; charset=utf-8']],
    ['/evento-alerta-v1.schema.json', [new URL('evento-alerta-v1.schema.json', pastaContratos), 'application/json; charset=utf-8']],
    ...nomesContratos.map(nome => [`/${nome}.openapi.json`, [new URL(`${nome}.openapi.json`, pastaContratos), 'application/json; charset=utf-8']]),
    ...['swagger-ui.css', 'swagger-ui-bundle.js', 'swagger-ui-standalone-preset.js'].map(nome => [
      `/${nome}`, [path.join(swaggerUi.getAbsoluteFSPath(), nome), nome.endsWith('.css') ? 'text/css; charset=utf-8' : 'text/javascript; charset=utf-8']
    ])
  ])
  return createServer(async (req, res) => {
    res.setHeader('Cache-Control', 'no-store')
    if (!['GET', 'HEAD'].includes(req.method)) {
      res.writeHead(405, { Allow: 'GET, HEAD' }); res.end(); return
    }
    const arquivo = arquivos.get(new URL(req.url, 'http://127.0.0.1').pathname)
    if (!arquivo) { res.writeHead(404); res.end('Arquivo não disponível'); return }
    try {
      const body = await readFile(arquivo[0])
      res.writeHead(200, { 'Content-Type': arquivo[1] })
      res.end(req.method === 'HEAD' ? undefined : body)
    } catch { res.writeHead(500); res.end('Falha ao carregar documentação') }
  })
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const porta = Number(process.argv[2] ?? 3080)
  if (!Number.isInteger(porta) || porta < 1 || porta > 65535) throw new Error('Informe uma porta válida')
  const server = criarServidorDocs()
  server.on('error', () => { console.error('Não foi possível iniciar o visualizador; confira a porta.'); process.exitCode = 1 })
  server.listen(porta, '127.0.0.1', () => console.log(`Documentação local: http://127.0.0.1:${porta}`))
}
