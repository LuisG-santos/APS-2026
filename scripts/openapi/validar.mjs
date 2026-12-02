import { readFile } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import SwaggerParser from '@apidevtools/swagger-parser'
import Ajv from 'ajv'
import addFormats from 'ajv-formats'

export const pastaContratos = new URL('../../docs/openapi/', import.meta.url)
export const nomesContratos = ['alagamento', 'qualidade-ar', 'transito', 'worker-alertas']
const metodos = ['get', 'post', 'put', 'patch', 'delete', 'head', 'options', 'trace']

function criarValidador() {
  const ajv = new Ajv({ allErrors: true, strict: false, strictNumbers: true })
  addFormats(ajv)
  return ajv
}

export async function carregarContrato(nome) {
  if (!nomesContratos.includes(nome)) throw new Error('Contrato desconhecido')
  const original = JSON.parse(await readFile(new URL(`${nome}.openapi.json`, pastaContratos), 'utf8'))
  // Todos os contratos são autocontidos. Nenhum $ref pode abrir rede ou outros arquivos.
  const documento = await SwaggerParser.validate(structuredClone(original), {
    resolve: { external: false, file: false, http: false }, dereference: { circular: false }
  })
  const ajv = criarValidador()
  for (const schema of Object.values(documento.components.schemas)) ajv.compile(schema)
  function conferir(schema, valor, contexto) {
    const validar = ajv.compile(schema)
    if (!validar(valor)) throw new Error(`${contexto}: ${ajv.errorsText(validar.errors)}`)
  }
  return { original, documento, conferir }
}

export async function carregarEvento() {
  const schema = JSON.parse(await readFile(new URL('evento-alerta-v1.schema.json', pastaContratos), 'utf8'))
  const ajv = criarValidador()
  const validar = ajv.compile(schema)
  return { schema, validar, conferir(valor) {
    if (!validar(valor)) throw new Error(`Evento v1: ${ajv.errorsText(validar.errors)}`)
  } }
}

export function conferirExemplos({ documento, conferir }) {
  let quantidade = 0
  const ids = new Set()
  function mediaExamples(media, contexto) {
    for (const item of Object.values(media.examples ?? {})) {
      conferir(media.schema, item.value, contexto)
      quantidade++
    }
    if ('example' in media) { conferir(media.schema, media.example, contexto); quantidade++ }
  }
  for (const [caminho, item] of Object.entries(documento.paths)) {
    for (const metodo of metodos) {
      const op = item[metodo]
      if (!op) continue
      if (!op.operationId || ids.has(op.operationId)) throw new Error(`operationId ausente/duplicado: ${caminho}`)
      ids.add(op.operationId)
      const parametros = [...(item.parameters ?? []), ...(op.parameters ?? [])]
      const chaves = parametros.map(p => `${p.in}:${p.name}`)
      if (new Set(chaves).size !== chaves.length) throw new Error(`Parâmetro duplicado: ${caminho}`)
      for (const parametro of parametros) {
        if ('example' in parametro) {
          conferir(parametro.schema, parametro.example, `${caminho}: parâmetro ${parametro.name}`)
          quantidade++
        }
      }
      for (const media of Object.values(op.requestBody?.content ?? {})) mediaExamples(media, `${metodo} ${caminho}: entrada`)
      for (const [status, resposta] of Object.entries(op.responses)) {
        for (const media of Object.values(resposta.content ?? {})) mediaExamples(media, `${metodo} ${caminho}: ${status}`)
        for (const [nome, header] of Object.entries(resposta.headers ?? {})) {
          if ('example' in header) { conferir(header.schema, header.example, `${caminho}: ${nome}`); quantidade++ }
        }
      }
    }
  }
  return quantidade
}

async function main() {
  for (const nome of nomesContratos) {
    const contrato = await carregarContrato(nome)
    console.log(`${nome}: OpenAPI válido; ${conferirExemplos(contrato)} exemplos de corpos/parâmetros/headers conferidos`)
  }
  const evento = await carregarEvento()
  for (const exemplo of evento.schema.examples) evento.conferir(exemplo)
  console.log(`evento-alerta-v1: JSON Schema válido; ${evento.schema.examples.length} exemplos conferidos`)
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => { console.error(error.message); process.exitCode = 1 })
}
