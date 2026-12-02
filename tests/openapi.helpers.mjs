import assert from 'node:assert/strict'
import { once } from 'node:events'

export async function abrirHttp(t, app) {
  const server = app.listen(0, '127.0.0.1')
  await once(server, 'listening')
  t.after(() => new Promise(resolve => { server.close(resolve); server.closeAllConnections() }))
  return `http://127.0.0.1:${server.address().port}`
}

export async function conferirResposta(contrato, caminho, metodo, resposta, status) {
  assert.equal(resposta.status, status, `${metodo} ${caminho}`)
  const declarada = contrato.documento.paths[caminho][metodo].responses[status]
  assert.ok(declarada, `Resposta ${status} não documentada: ${caminho}`)
  const tipo = resposta.headers.get('content-type')?.split(';')[0]
  assert.ok(declarada.content[tipo], `Content-Type não documentado: ${tipo}`)
  const texto = await resposta.text()
  const body = tipo === 'application/json' ? JSON.parse(texto) : texto
  contrato.conferir(declarada.content[tipo].schema, body, `${metodo} ${caminho}: HTTP ${status}`)
  for (const [nome, header] of Object.entries(declarada.headers ?? {})) {
    const valor = resposta.headers.get(nome)
    assert.ok(valor, `Header ausente: ${nome}`)
    contrato.conferir(header.schema, valor, nome)
  }
  if (tipo === 'application/json' && body.error) {
    const exemplos = Object.values(declarada.content[tipo].examples ?? {}).map(e => e.value.error)
    assert.ok(exemplos.includes(body.error), `Mensagem não exemplificada: ${body.error}`)
  }
  return body
}

export function post(url, body) {
  return fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}
