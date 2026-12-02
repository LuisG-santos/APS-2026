import { randomUUID } from 'node:crypto'
import type { DominioAlerta, EventoAlerta } from './contracts.js'

export const SCHEMAS_DOMINIO = { ALAGAMENTO: 'alagamento', QUALIDADE_AR: 'qualidade_ar', TRANSITO: 'transito' } as const
interface BancoOutbox {
  $queryRawUnsafe<T>(sql: string, ...values: unknown[]): Promise<T>
  $executeRawUnsafe(sql: string, ...values: unknown[]): Promise<number>
}
export type TarefaReservada = EventoAlerta & { id: number; publicacaoToken: string }
export function createOutboxRepository(prisma: BancoOutbox, dominio: keyof typeof SCHEMAS_DOMINIO) {
  if (!Object.hasOwn(SCHEMAS_DOMINIO, dominio)) throw new Error('Dominio de outbox invalido')
  // Identificador vem exclusivamente desta lista fixa, nunca do JSON recebido.
  const tabela = `"${SCHEMAS_DOMINIO[dominio]}"."TarefaAlerta"`
  return {
    async reservar(): Promise<TarefaReservada | null> {
      const token = randomUUID()
      const rows = await prisma.$queryRawUnsafe<TarefaReservada[]>(`
        WITH candidata AS (
          SELECT "id" FROM ${tabela}
          WHERE "publicacaoAte" IS NULL OR "publicacaoAte" <= CURRENT_TIMESTAMP
          ORDER BY "id" FOR UPDATE SKIP LOCKED LIMIT 1
        )
        UPDATE ${tabela} AS t
        SET "publicacaoToken" = $1, "publicacaoAte" = CURRENT_TIMESTAMP + INTERVAL '15 seconds'
        FROM candidata c WHERE t."id" = c."id"
        RETURNING t."id", t."dominio", t."leituraId", t."sensorId", t."valor", t."timestamp", t."publicacaoToken"
      `, token)
      return rows[0] ?? null
    },
    async confirmar(id: number, token: string) {
      return prisma.$executeRawUnsafe(`DELETE FROM ${tabela} WHERE "id" = $1 AND "publicacaoToken" = $2`, id, token)
    },
    async liberar(id: number, token: string) {
      return prisma.$executeRawUnsafe(`UPDATE ${tabela} SET "publicacaoToken" = NULL, "publicacaoAte" = NULL WHERE "id" = $1 AND "publicacaoToken" = $2`, id, token)
    },
    dominio: dominio as DominioAlerta
  }
}
export type OutboxRepository = ReturnType<typeof createOutboxRepository>
