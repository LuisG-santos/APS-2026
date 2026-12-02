-- Conexao de migration deve usar schema=alertas.
SET search_path TO "alertas";

-- O schema é criado pelo provisionador administrativo antes desta migration.

-- CreateEnum
CREATE TYPE "DominioAlerta" AS ENUM ('ALAGAMENTO', 'QUALIDADE_AR', 'TRANSITO');

-- CreateTable
CREATE TABLE "Alerta" (
    "id" SERIAL NOT NULL,
    "dominio" "DominioAlerta" NOT NULL,
    "leituraId" INTEGER NOT NULL,
    "sensorId" INTEGER NOT NULL,
    "valor" DOUBLE PRECISION NOT NULL,
    "limite" DOUBLE PRECISION NOT NULL,
    "timestamp" TIMESTAMP(3) NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "Alerta_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE INDEX "Alerta_dominio_sensorId_timestamp_idx" ON "Alerta"("dominio", "sensorId", "timestamp");

-- CreateIndex
CREATE UNIQUE INDEX "Alerta_dominio_leituraId_key" ON "Alerta"("dominio", "leituraId");


REVOKE ALL ON ALL TABLES IN SCHEMA "alertas" FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA "alertas" FROM PUBLIC;
