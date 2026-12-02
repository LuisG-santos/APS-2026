export const DOMINIOS = ['ALAGAMENTO', 'QUALIDADE_AR', 'TRANSITO'] as const
export type DominioAlerta = typeof DOMINIOS[number]
export function isDominioAlerta(value: unknown): value is DominioAlerta {
  return typeof value === 'string' && DOMINIOS.some(dominio => dominio === value)
}
export type EventoAlerta = { dominio: DominioAlerta; leituraId: number; sensorId: number; valor: number; timestamp: Date }
export type AlertaResponse = {
  id: number; dominio: DominioAlerta; leituraId: number; sensorId: number
  valor: number; limite: number; timestamp: string; createdAt: string
}
export interface ConsultaAlertas { listar(dominio: DominioAlerta): Promise<AlertaResponse[]> }
