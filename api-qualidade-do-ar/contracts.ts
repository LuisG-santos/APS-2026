import { TipoSensorQualidadeAr, type Prisma, type SensorQualidadeAr } from '../generated/prisma/qualidade-ar/index.js'
import type { CreatedJson, ReadingJson } from '../shared/serialization.js'
import { isFiniteNumber, isNonEmptyString, isRecord, isSensorId } from '../shared/validation.js'

export interface SensorQualidadeArBody {
  nome: string
  tipo: TipoSensorQualidadeAr
  estacao: string
}

export interface Mp25Medida {
  mp25: number
  co?: never
  no2?: never
  temperatura?: never
}

export interface CoMedida {
  mp25?: never
  co: number
  no2?: never
  temperatura?: never
}

export interface No2Medida {
  mp25?: never
  co?: never
  no2: number
  temperatura?: never
}

export interface TemperaturaMedida {
  mp25?: never
  co?: never
  no2?: never
  temperatura: number
}

export type MedidaQualidadeAr = Mp25Medida | CoMedida | No2Medida | TemperaturaMedida

export type QualidadeArBody = {
  sensorId: number
  timestamp: string
} & MedidaQualidadeAr

export type SensorQualidadeArResponse = CreatedJson<SensorQualidadeAr>
export type QualidadeArComSensor = Prisma.QualidadeArGetPayload<{ include: { sensor: true } }>
export type QualidadeArResponse = Omit<ReadingJson<QualidadeArComSensor>, 'sensor'> & {
  sensor: SensorQualidadeArResponse
}

export interface MediaEstacao {
  estacao: string
  quantidade: number
  mediaMp25: number
}

export interface MediaEstacoesQuery {
  de?: string
  ate?: string
}

export interface MediaEstacoesResponse {
  de: string
  ate: string
  unidade: 'µg/m³'
  estacoes: MediaEstacao[]
}

export function isMediaEstacoesQuery(value: unknown): value is MediaEstacoesQuery {
  return isRecord(value) && Object.keys(value).every(chave =>
    (chave === 'de' || chave === 'ate') && typeof value[chave] === 'string')
}

function isTipoSensor(value: unknown): value is TipoSensorQualidadeAr {
  return value === TipoSensorQualidadeAr.MP25 || value === TipoSensorQualidadeAr.CO || value === TipoSensorQualidadeAr.NO2 || value === TipoSensorQualidadeAr.TEMPERATURA
}

export function isSensorQualidadeArBody(value: unknown): value is SensorQualidadeArBody {
  return isRecord(value) && isNonEmptyString(value.nome) && isTipoSensor(value.tipo) && isNonEmptyString(value.estacao)
}

export function isQualidadeArBody(value: unknown): value is QualidadeArBody {
  if (!isRecord(value) || !isSensorId(value.sensorId) || typeof value.timestamp !== 'string') return false
  if ('no3' in value || 'estacao' in value) return false
  return (
    (isFiniteNumber(value.mp25) && value.co === undefined && value.no2 === undefined && value.temperatura === undefined) ||
    (value.mp25 === undefined && isFiniteNumber(value.co) && value.no2 === undefined && value.temperatura === undefined) ||
    (value.mp25 === undefined && value.co === undefined && isFiniteNumber(value.no2) && value.temperatura === undefined) ||
    (value.mp25 === undefined && value.co === undefined && value.no2 === undefined && isFiniteNumber(value.temperatura))
  )
}
