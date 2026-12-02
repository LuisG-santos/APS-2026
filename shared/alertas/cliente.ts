import { isFiniteNumber, isRecord, isSensorId, parseSensorTimestamp } from '../validation.js'
import { isDominioAlerta, type AlertaResponse, type ConsultaAlertas, type DominioAlerta } from './contracts.js'

export const alertasNaoConfigurados: ConsultaAlertas = {
  async listar() { throw new Error('Cliente de alertas nao configurado') }
}
function resposta(value: unknown, dominio: DominioAlerta): AlertaResponse {
  if (!isRecord(value) || value.dominio !== dominio || !isSensorId(value.id) ||
      !isSensorId(value.leituraId) || !isSensorId(value.sensorId) || !isFiniteNumber(value.valor) ||
      !isFiniteNumber(value.limite) || value.limite < 0 || typeof value.timestamp !== 'string' ||
      typeof value.createdAt !== 'string' || !parseSensorTimestamp(value.timestamp) || !parseSensorTimestamp(value.createdAt)) {
    throw new Error('Resposta de alertas invalida')
  }
  return { id: value.id, dominio, leituraId: value.leituraId, sensorId: value.sensorId,
    valor: value.valor, limite: value.limite, timestamp: value.timestamp, createdAt: value.createdAt }
}
export function createClienteAlertas(baseUrl: string, enviar: typeof fetch = fetch, timeoutMs = 3000): ConsultaAlertas {
  let base: URL
  try { base = new URL(baseUrl) } catch { throw new Error('ALERTAS_URL invalida') }
  if (!['http:', 'https:'].includes(base.protocol) || base.username || base.password) throw new Error('ALERTAS_URL invalida')
  return {
    async listar(dominio) {
      if (!isDominioAlerta(dominio)) throw new Error('Dominio invalido')
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), timeoutMs)
      try {
        const r = await enviar(new URL(`/interno/alertas/${dominio}`, base), { signal: controller.signal })
        if (r.status !== 200) throw new Error('Servico de alertas indisponivel')
        const body: unknown = await r.json()
        if (!Array.isArray(body)) throw new Error('Resposta de alertas invalida')
        return body.map(value => resposta(value, dominio))
      } finally { clearTimeout(timer) }
    }
  }
}
