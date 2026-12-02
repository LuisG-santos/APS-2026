import 'dotenv/config'
import { PrismaClient } from '../../generated/prisma/alertas/index.js'
import { createAlertasRepository } from './alertas.repository.js'
import { createWorkerApp } from './app.js'
import { validarUrlRuntime } from '../database.js'
import { createAlertasService, carregarLimites } from './alertas.service.js'
import { iniciarWorker } from './worker.js'

const limites = carregarLimites(process.env)
const url = process.env.RABBITMQ_URL?.trim()
if (!url) throw new Error('Configure RABBITMQ_URL para iniciar o worker')
const port = Number(process.env.WORKER_PORT ?? 3004)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('WORKER_PORT invalida')
const databaseUrl = validarUrlRuntime(process.env.ALERTAS_DATABASE_URL ?? process.env.DATABASE_URL, 'alertas')
const prisma = new PrismaClient({ datasources: { db: { url: databaseUrl } } })
const repository = createAlertasRepository(prisma)
const worker = iniciarWorker(repository, url, limites)
const app = createWorkerApp(createAlertasService(repository, limites), () => worker.verificarConexao())
const server = app.listen(port, () => { console.log(`Worker: health na porta ${port}`) })
let encerrando = false
function encerrar() {
  if (encerrando) return
  encerrando = true
  const fimWorker = worker.fechar()
  server.close(() => {
    void fimWorker.then(() => prisma.$disconnect()).catch(() => { process.exitCode = 1 })
  })
}
process.once('SIGINT', encerrar)
process.once('SIGTERM', encerrar)
