import type { Prisma, PrismaClient } from '../../generated/prisma/qualidade-ar/index.js'
import type { MedidaQualidadeAr, MediaEstacao } from '../contracts.js'

type NovaLeitura = { sensorId: number; timestamp: Date } & MedidaQualidadeAr

export function createLeiturasRepository(prisma: PrismaClient) {
  return {
    mediasPorEstacao(de: Date, ate: Date) {
      // A estação pertence ao cadastro. Só PM2.5 participa da média e da contagem.
      // O tagged template do Prisma envia as datas como parâmetros SQL.
      return prisma.$queryRaw<MediaEstacao[]>`
        SELECT s."estacao", COUNT(*)::int AS "quantidade", AVG(l."mp25") AS "mediaMp25"
        FROM "qualidade_ar"."QualidadeAr" l
        JOIN "qualidade_ar"."SensorQualidadeAr" s ON s."id" = l."sensorId"
        WHERE s."tipo" = 'MP25' AND l."mp25" IS NOT NULL
          AND l."timestamp" >= ${de} AND l."timestamp" < ${ate}
        GROUP BY s."estacao"
        ORDER BY s."estacao"
      `
    },
    listar() {
      return prisma.qualidadeAr.findMany({ include: { sensor: true } })
    },
    criar(leitura: NovaLeitura) {
      const data: Prisma.QualidadeArUncheckedCreateInput = leitura
      const valor = leitura.mp25
      if (valor === undefined) return prisma.qualidadeAr.create({ data, include: { sensor: true } })
      return prisma.$transaction(async tx => {
        const criada = await tx.qualidadeAr.create({ data, include: { sensor: true } })
        await tx.tarefaAlerta.create({ data: { dominio: 'QUALIDADE_AR', leituraId: criada.id,
          sensorId: criada.sensorId, valor, timestamp: criada.timestamp } })
        return criada
      })
    },
    async verificarConexao(): Promise<void> {
      await prisma.$queryRaw`SELECT 1`
    }
  }
}

export type LeiturasRepository = ReturnType<typeof createLeiturasRepository>
