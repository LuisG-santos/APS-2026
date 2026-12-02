import express from 'express'
import { serializeReading } from '../serialization.js'
import { identificarInstancia } from '../identificacao.js'
import { isDominioAlerta } from './contracts.js'
import type { createAlertasService } from './alertas.service.js'

export function createWorkerApp(service: Pick<ReturnType<typeof createAlertasService>, 'listar'>, verificarConexao: () => Promise<void>) {
  const app = express()
  app.use(identificarInstancia)
  app.get('/health/live', (_req, res) => { res.json({ status: 'ok' }) })
  app.get('/health/ready', async (_req, res) => {
    try { await verificarConexao(); res.json({ status: 'ready' }) }
    catch { res.status(503).json({ status: 'unavailable' }) }
  })
  app.get('/interno/alertas/:dominio', async (req, res) => {
    if (!isDominioAlerta(req.params.dominio)) { res.status(400).json({ error: 'dominio invalido' }); return }
    try { res.json((await service.listar(req.params.dominio)).map(serializeReading)) }
    catch { console.error('Falha ao consultar alertas.'); res.status(500).json({ error: 'erro ao consultar os alertas' }) }
  })
  return app
}
