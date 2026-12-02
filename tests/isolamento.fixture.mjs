import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { readdir, readFile } from 'node:fs/promises'
import { PrismaClient as AdminClient } from '@prisma/client'
import { PrismaClient as AlagamentoClient } from '../dist/generated/prisma/alagamento/index.js'
import { PrismaClient as QualidadeClient } from '../dist/generated/prisma/qualidade-ar/index.js'
import { PrismaClient as TransitoClient } from '../dist/generated/prisma/transito/index.js'
import { PrismaClient as AlertasClient } from '../dist/generated/prisma/alertas/index.js'
import { provisionar, copiarLegado } from '../scripts/banco/isolamento.mjs'
import { executarPrisma } from '../scripts/prisma.mjs'

export const SENHA_TESTE='somente-teste-descartavel-2026'
export async function bancoIsolado(t) {
 const adminUrl=process.env.TEST_ADMIN_DATABASE_URL
 assert.ok(adminUrl,'TEST_ADMIN_DATABASE_URL deve apontar para uma instancia exclusiva de testes')
 const controle=new AdminClient({datasources:{db:{url:adminUrl}}}),nome='aps_test_'+randomUUID().replaceAll('-','')
 await controle.$executeRawUnsafe(`CREATE DATABASE "${nome}"`)
 const url=new URL(adminUrl);url.pathname='/'+nome;url.searchParams.set('schema','public')
 const db=new AdminClient({datasources:{db:{url:url.toString()}}}),clientes=[]
 t.after(async()=>{
  await Promise.all(clientes.map(c=>c.$disconnect()));await db.$disconnect()
  try {await controle.$executeRawUnsafe(`DROP DATABASE "${nome}"`)}finally{await controle.$disconnect()}
 })
 return {db,clientes,url,async preparar(comLegado=true){
  if(comLegado){
   const root=new URL('../prisma/migrations/',import.meta.url)
   for(const dir of (await readdir(root)).filter(n=>/^\d/.test(n)).sort()){
    const text=(await readFile(new URL(dir+'/migration.sql',root),'utf8')).replace(/--[^\n]*/g,'')
    for(const part of text.split(/(DO \$\$[\s\S]*?\$\$;)/).map(s=>s.trim()).filter(Boolean)){
     if(part.startsWith('DO $$'))await db.$executeRawUnsafe(part)
     else for(const sql of part.split(';').map(s=>s.trim()).filter(Boolean))if(!/^(BEGIN|COMMIT)$/i.test(sql))await db.$executeRawUnsafe(sql)
    }
   }
   for(const [sensor,leitura,tipo,id,campo,valor,extra] of [
    ['SensorAlagamento','Alagamento','NIVEL_CORREGO',7,'nivelCorregoCm',180,''],
    ['SensorQualidadeAr','QualidadeAr','MP25',11,'mp25',40,',"estacao"'],
    ['SensorTransito','Transito','OCUPACAO',13,'ocupacao',0.95,'']]){
    await db.$executeRawUnsafe(`INSERT INTO "public"."${sensor}" ("id","nome","tipo","createdAt"${extra}) VALUES (${id},'origem-${id}','${tipo}','2025-01-01T00:00:00.123'${extra?",'Estação Centro'":''})`)
    await db.$executeRawUnsafe(`INSERT INTO "public"."${leitura}" ("id","sensorId","timestamp","${campo}","createdAt") VALUES (${id+10},${id},'2026-01-01T12:00:00.123',${valor},'2026-01-01T12:01:00.456')`)
   }
   await db.$executeRawUnsafe(`INSERT INTO "public"."TarefaAlerta" ("id","dominio","leituraId","sensorId","valor","timestamp") VALUES (1,'ALAGAMENTO',17,7,180,'2026-01-01T12:00:00.123'),(2,'QUALIDADE_AR',21,11,40,'2026-01-01T12:00:00.123'),(3,'TRANSITO',23,13,0.95,'2026-01-01T12:00:00.123')`)
   await db.$executeRawUnsafe(`INSERT INTO "public"."Alerta" ("id","dominio","leituraId","sensorId","valor","limite","timestamp","createdAt") VALUES (5,'ALAGAMENTO',17,7,180,150,'2026-01-01T12:00:00.123','2026-01-01T12:02:00.789')`)
   await db.$queryRawUnsafe(`SELECT setval(pg_get_serial_sequence('public."Alagamento"','id'),1000,true)`)
   await db.$queryRawUnsafe(`SELECT setval(pg_get_serial_sequence('public."TarefaAlerta"','id'),100,true)`)
  }
  await provisionar(db,Object.fromEntries(['aps_migracao','aps_alagamento','aps_qualidade_ar','aps_transito','aps_alertas'].map(k=>[k,SENHA_TESTE])))
  for(const [folder,schema] of [['alagamento','alagamento'],['qualidade-ar','qualidade_ar'],['transito','transito'],['alertas','alertas']]){
   const migrationUrl=new URL(url);migrationUrl.username='aps_migracao';migrationUrl.password=SENHA_TESTE;migrationUrl.searchParams.set('schema',schema)
   const key='MIGRATION_DATABASE_URL_'+schema.toUpperCase(),previous=process.env[key]
   process.env[key]=migrationUrl.toString()
   try {await executarPrisma('migrate',folder)}finally{if(previous===undefined)delete process.env[key];else process.env[key]=previous}
  }
  if(comLegado)await copiarLegado(db)
 },client(Client,schema,role){
   const connection=new URL(url);connection.username=role;connection.password=SENHA_TESTE;connection.searchParams.set('schema',schema)
   const c=new Client({datasources:{db:{url:connection.toString()}}});clientes.push(c);return c
 },clients(){return {
   alagamento:this.client(AlagamentoClient,'alagamento','aps_alagamento'),
   qualidade:this.client(QualidadeClient,'qualidade_ar','aps_qualidade_ar'),
   transito:this.client(TransitoClient,'transito','aps_transito'),
   alertas:this.client(AlertasClient,'alertas','aps_alertas')
 }}}
}
