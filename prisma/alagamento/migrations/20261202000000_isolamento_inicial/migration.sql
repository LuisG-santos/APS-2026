-- Conexao de migration deve usar schema=alagamento.
SET search_path TO "alagamento";

-- O schema é criado pelo provisionador administrativo antes desta migration.

-- CreateEnum
CREATE TYPE "TipoSensorAlagamento" AS ENUM ('NIVEL_CORREGO', 'PLUVIOMETRO', 'NIVEL_VIA');

-- CreateEnum
CREATE TYPE "DominioAlerta" AS ENUM ('ALAGAMENTO', 'QUALIDADE_AR', 'TRANSITO');

-- CreateTable
CREATE TABLE "SensorAlagamento" (
    "id" SERIAL NOT NULL,
    "nome" TEXT NOT NULL,
    "tipo" "TipoSensorAlagamento" NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "SensorAlagamento_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "Alagamento" (
    "id" SERIAL NOT NULL,
    "sensorId" INTEGER NOT NULL,
    "timestamp" TIMESTAMP(3) NOT NULL,
    "nivelCorregoCm" DOUBLE PRECISION,
    "chuvaAcumuladaMm" DOUBLE PRECISION,
    "nivelAguaViaCm" DOUBLE PRECISION,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "Alagamento_pkey" PRIMARY KEY ("id")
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
CREATE UNIQUE INDEX "SensorAlagamento_nome_key" ON "SensorAlagamento"("nome");

-- CreateIndex
CREATE INDEX "Alagamento_sensorId_timestamp_idx" ON "Alagamento"("sensorId", "timestamp");

-- CreateIndex
CREATE UNIQUE INDEX "TarefaAlerta_dominio_leituraId_key" ON "TarefaAlerta"("dominio", "leituraId");

-- AddForeignKey
ALTER TABLE "Alagamento" ADD CONSTRAINT "Alagamento_sensorId_fkey" FOREIGN KEY ("sensorId") REFERENCES "SensorAlagamento"("id") ON DELETE RESTRICT ON UPDATE CASCADE;


ALTER TABLE "alagamento"."Alagamento" ADD CONSTRAINT "Alagamento_uma_medida_check" CHECK (num_nonnulls("nivelCorregoCm", "chuvaAcumuladaMm", "nivelAguaViaCm") = 1);
ALTER TABLE "alagamento"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_dominio_check" CHECK ("dominio" = 'ALAGAMENTO');

REVOKE ALL ON ALL TABLES IN SCHEMA "alagamento" FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA "alagamento" FROM PUBLIC;

ALTER TABLE "alagamento"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_reserva_check" CHECK (("publicacaoToken" IS NULL) = ("publicacaoAte" IS NULL));
