-- Conexao de migration deve usar schema=qualidade_ar.
SET search_path TO "qualidade_ar";

-- O schema é criado pelo provisionador administrativo antes desta migration.

-- CreateEnum
CREATE TYPE "TipoSensorQualidadeAr" AS ENUM ('MP25', 'CO', 'NO2', 'TEMPERATURA');

-- CreateEnum
CREATE TYPE "DominioAlerta" AS ENUM ('ALAGAMENTO', 'QUALIDADE_AR', 'TRANSITO');

-- CreateTable
CREATE TABLE "SensorQualidadeAr" (
    "id" SERIAL NOT NULL,
    "nome" TEXT NOT NULL,
    "tipo" "TipoSensorQualidadeAr" NOT NULL,
    "estacao" TEXT NOT NULL,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "SensorQualidadeAr_pkey" PRIMARY KEY ("id")
);

-- CreateTable
CREATE TABLE "QualidadeAr" (
    "id" SERIAL NOT NULL,
    "sensorId" INTEGER NOT NULL,
    "timestamp" TIMESTAMP(3) NOT NULL,
    "mp25" DOUBLE PRECISION,
    "co" DOUBLE PRECISION,
    "no2" DOUBLE PRECISION,
    "temperatura" DOUBLE PRECISION,
    "createdAt" TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,

    CONSTRAINT "QualidadeAr_pkey" PRIMARY KEY ("id")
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
CREATE UNIQUE INDEX "SensorQualidadeAr_nome_key" ON "SensorQualidadeAr"("nome");

-- CreateIndex
CREATE INDEX "QualidadeAr_sensorId_timestamp_idx" ON "QualidadeAr"("sensorId", "timestamp");

-- CreateIndex
CREATE UNIQUE INDEX "TarefaAlerta_dominio_leituraId_key" ON "TarefaAlerta"("dominio", "leituraId");

-- AddForeignKey
ALTER TABLE "QualidadeAr" ADD CONSTRAINT "QualidadeAr_sensorId_fkey" FOREIGN KEY ("sensorId") REFERENCES "SensorQualidadeAr"("id") ON DELETE RESTRICT ON UPDATE CASCADE;


ALTER TABLE "qualidade_ar"."QualidadeAr" ADD CONSTRAINT "QualidadeAr_uma_medida_check" CHECK (num_nonnulls("mp25", "co", "no2", "temperatura") = 1);
ALTER TABLE "qualidade_ar"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_dominio_check" CHECK ("dominio" = 'QUALIDADE_AR');

REVOKE ALL ON ALL TABLES IN SCHEMA "qualidade_ar" FROM PUBLIC;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA "qualidade_ar" FROM PUBLIC;

ALTER TABLE "qualidade_ar"."TarefaAlerta" ADD CONSTRAINT "TarefaAlerta_reserva_check" CHECK (("publicacaoToken" IS NULL) = ("publicacaoAte" IS NULL));
