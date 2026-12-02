// Somente teste: respostas sintéticas dos exemplos OpenAPI, sem banco ou broker.
import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { setTimeout as esperar } from 'node:timers/promises'

for (const [dominio, porta] of [['alagamento', 3001], ['qualidade-ar', 3002], ['transito', 3003]]) {
  const spec = JSON.parse(await readFile(new URL(`../../docs/openapi/${dominio}.openapi.json`, import.meta.url), 'utf8'))
  let config = { cenario: 'sucesso', atraso: 0 }
  createServer(async (req, res) => {
    const rota = new URL(req.url, 'http://localhost').pathname
    const enviar = (status, body) => {
      res.writeHead(status, { 'Content-Type': 'application/json', 'X-Pod': `api-${dominio}-teste`, 'X-Versao': 'fixture-app05' })
      res.end(JSON.stringify(body))
    }
    if (rota === '/__teste__/config' && req.method === 'POST') {
      let body = ''; for await (const chunk of req) body += chunk
      config = { cenario: 'sucesso', atraso: 0, ...JSON.parse(body) }; enviar(200, { ok: true }); return
    }
    if (rota === '/health/live' || rota === '/health/ready') { enviar(200, { status: rota.endsWith('/live') ? 'ok' : 'ready' }); return }
    const operacao = spec.paths[rota]?.get
    if (!operacao) { enviar(404, { error: 'rota de teste inexistente' }); return }
    const atual = { ...config }
    if (atual.atraso) await esperar(atual.atraso)
    if (atual.cenario === 'erro') { enviar(500, { error: 'erro simulado no serviço' }); return }
    if (atual.cenario === 'invalido') { enviar(200, { formato: 'inválido' }); return }
    const exemplos = operacao.responses['200'].content['application/json'].examples
    let lista = structuredClone(Object.values(exemplos).find(e => Array.isArray(e.value) && e.value.length)?.value ?? [])
    if (rota === '/get/alertas') {
      const tipo = { alagamento: 'NIVEL_CORREGO', 'qualidade-ar': 'MP25', transito: 'OCUPACAO' }[dominio]
      const leitura = spec.paths[`/send/${dominio}`].post.responses['201'].content['application/json'].examples[tipo].value
      // Na prévia, o alerta deve apontar para a leitura/sensor que a própria fixture lista.
      lista[0].sensorId = leitura.sensorId; lista[0].leituraId = leitura.id
    }
    if (atual.cenario === 'vazio') lista = []
    if (atual.cenario === 'texto' && rota === '/get/sensores') lista[0].nome = '<img src=x onerror=alert(1)>'
    if (atual.cenario === 'muitos' && rota === '/get/sensores') lista = Array.from({ length: 125 }, (_, i) => ({ ...lista[0], id: i + 1, nome: `Sensor ${String(i + 1).padStart(3, '0')}` }))
    enviar(200, lista)
  }).listen(porta, '0.0.0.0')
}
