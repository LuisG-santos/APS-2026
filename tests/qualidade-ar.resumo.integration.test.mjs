import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { test } from 'node:test'
import { PrismaClient } from '@prisma/client'
import { createLeiturasRepository } from '../dist/api-qualidade-do-ar/repositories/leituras.repository.js'

test('PostgreSQL: PM2.5 por estacao, zeros, varios sensores, limites e outros tipos', {skip:!process.env.TEST_DATABASE_URL}, async () => {
  const prisma=new PrismaClient({datasources:{db:{url:process.env.TEST_DATABASE_URL}}})
  const nome='resumo-'+randomUUID(),ids=[]
  try {
    for(const [tipo,estacao] of [['MP25',nome+'-a'],['MP25',nome+'-a'],['MP25',nome+'-b'],['CO',nome+'-a']]) {
      const sensor=await prisma.sensorQualidadeAr.create({data:{nome:nome+'-'+ids.length,tipo,estacao}});ids.push(sensor.id)
    }
    const de=new Date('2001-01-01T00:00:00Z'),ate=new Date('2001-01-02T00:00:00Z')
    await prisma.qualidadeAr.createMany({data:[
      {sensorId:ids[0],timestamp:de,mp25:10},
      {sensorId:ids[1],timestamp:new Date('2001-01-01T01:00:00Z'),mp25:30},
      {sensorId:ids[2],timestamp:de,mp25:0},
      {sensorId:ids[0],timestamp:ate,mp25:30},
      {sensorId:ids[3],timestamp:de,co:1}
    ]})
    const repository=createLeiturasRepository(prisma)
    const r=(await repository.mediasPorEstacao(de,ate)).filter(e=>e.estacao.startsWith(nome))
    assert.deepEqual(r,[{estacao:nome+'-a',quantidade:2,mediaMp25:20},{estacao:nome+'-b',quantidade:1,mediaMp25:0}])
    assert.deepEqual(await repository.mediasPorEstacao(new Date('1900-01-01Z'),new Date('1900-01-02Z')),[])
  } finally {
    await prisma.qualidadeAr.deleteMany({where:{sensorId:{in:ids}}})
    await prisma.sensorQualidadeAr.deleteMany({where:{id:{in:ids}}})
    await prisma.$disconnect()
  }
})
