-- Conexao de migration deve usar schema=transito.
SET search_path TO "transito";

-- O schema é criado pelo provisionador administrativo antes desta migration.

-- CreateEnum
CREATE TYPE "TipoSensorTransito" AS ENUM ('RADAR', 'GPS', 'OCUPACAO');

-- CreateEnum
CREATE TYPE "DominioAlerta" AS ENUM ('ALAGAMENTO', 'QUALIDADE_AR', 'TRANSITO');

-- CreateTable
CREATE TABLE "SensorTransito" (
    "id" SERIAL NOT NULL,
    "nome" TEXT NOT NULL,
    "tipo" "TipoSensorTransito" NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "SensorTransito_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "Transito" (
    "id" SERIAL NOT NULL,
    "sensorId" INTEGER NOT NULL,
    "timestamp" TIMESTAMP(3) NOT NULL,
    "posicao" TEXT,
    "velocidade" DOUBLE PRECISION,
    "ocupacao" DOUBLE PRECISION,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "Transito_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "TarefaAlerta" (
    "publicacaoToken" TEXT,
    "publicacaoAte" TIMESTAMPTZ(3),
    "id" SERIAL NOT NULL,
    "dominio" "DominioAlerta" NOT NULL,
    "leituraId" INTEGER NOT NULL,
    "sensorId" INTEGER NOT NULL,
    "valor" DOUBLE PRECISION NOT NULL,
    "timestamp" TIMESTAMP(3) NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "TarefaAlerta_pkey" PRIMARY KEY ("id")
);

-- CreateIndex
CREATE UNIQUE INDEX "SensorTransito_nome_key" ON "SensorTransito"("nome");

-- CreateIndex
CREATE INDEX "Transito_sensorId_timestamp_idx" ON "Transito"("sensorId", "timestamp");

-- CreateIndex
CREATE UNIQUE INDEX "TarefaAlerta_dominio_leituraId_key" ON "TarefaAlerta"("dominio", "leituraId");

-- AddForeignKey
ALTER TABLE "Transito" ADD CONSTRAINT "Transito_sensorId_fkey" FOREIGN KEY ("sensorId") REFERENCES "SensorTransito"("id") ON DELETE RESTRICT ON UPDATE CASCADE;


ALTER TABLE "transito"."Transito" ADD CONSTRAINT "Transito_uma_medida_check" CHECK (num_nonnulls("posicao", "velocidade", "ocupacao") = 1);
ALTER TABLE "transito"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_dominio_check" CHECK ("dominio" = 'TRANSITO');

REVOKE ALL ON ALL TABLES IN SCHEMA "transito" FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA "transito" FROM PUBLIC;

ALTER TABLE "transito"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_reserva_check" CHECK (("publicacaoToken" IS NULL) = ("publicacaoAte" IS NULL));
