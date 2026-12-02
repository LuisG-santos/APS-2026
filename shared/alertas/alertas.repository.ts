import type { PrismaClient } from '../../generated/prisma/alertas/index.js'
import type { DominioAlerta, EventoAlerta } from './contracts.js'
export type { EventoAlerta } from './contracts.js'

// O client gerado deste processo não contém sensores, leituras ou outboxes.
export function createAlertasRepository(prisma: PrismaClient) {
  return {
    listar(dominio: DominioAlerta) {
      return prisma.alerta.findMany({ where: { dominio }, orderBy: [{ timestamp: 'desc' }, { id: 'desc' }] })
    },
    salvar(evento: EventoAlerta, limite: number) {
      return prisma.alerta.upsert({
        where: { dominio_leituraId: { dominio: evento.dominio, leituraId: evento.leituraId } },
        create: { ...evento, limite }, update: {}
      })
    },
    async verificarConexao() { await prisma.$queryRaw`SELECT 1` }
  }
}
export type AlertasRepository = ReturnType<typeof createAlertasRepository>
