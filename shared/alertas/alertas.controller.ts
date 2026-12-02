import type { Request, Response } from 'express'
import type { ConsultaAlertas, DominioAlerta } from './contracts.js'
export function createAlertasController(service: ConsultaAlertas, dominio: DominioAlerta) {
  return {
    async listar(_req: Request, res: Response): Promise<void> {
      try { res.json(await service.listar(dominio)) }
      catch {
        console.error('Falha ao consultar o servico interno de alertas.')
        res.status(500).json({ error: 'erro ao consultar os alertas' })
      }
    }
  }
}
