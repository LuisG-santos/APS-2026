import 'dotenv/config'
import { PrismaClient } from '../generated/prisma/qualidade-ar/index.js'
import { createCacheRedis } from '../shared/cache.js'
import { createApp } from './app.js'
import { validarUrlRuntime } from '../shared/database.js'
import { createClienteAlertas } from '../shared/alertas/cliente.js'
import { createOutboxRepository } from '../shared/alertas/outbox.repository.js'
import { iniciarPublicador } from '../shared/alertas/publicador.js'

const databaseUrl = validarUrlRuntime(process.env.QUALIDADE_AR_DATABASE_URL ?? process.env.DATABASE_URL, 'qualidade_ar')
const urlFila = process.env.RABBITMQ_URL?.trim()
const urlAlertas = process.env.ALERTAS_URL?.trim()
if (!urlFila || !urlAlertas) throw new Error('Configure RABBITMQ_URL e ALERTAS_URL')
const prisma = new PrismaClient({ datasources: { db: { url: databaseUrl } } })
const publicador = iniciarPublicador(createOutboxRepository(prisma, 'QUALIDADE_AR'), urlFila)
const alertas = createClienteAlertas(urlAlertas)
const cache = createCacheRedis(process.env.REDIS_URL)
const port = Number(process.env.PORT ?? 3002)

const server = createApp(prisma, cache, alertas).listen(port, () => {
  console.log(`API rodando em http://localhost:${port}`)
})

let encerrando = false
function encerrar() {
  if (encerrando) return
  encerrando = true
  const fimPublicador = publicador.fechar()
  server.close(() => {
    cache.fechar()
    void fimPublicador.then(() => prisma.$disconnect()).catch(() => { console.error('Falha ao encerrar o servico.'); process.exitCode = 1 })
  })
}
process.once('SIGTERM', encerrar)
process.once('SIGINT', encerrar)
