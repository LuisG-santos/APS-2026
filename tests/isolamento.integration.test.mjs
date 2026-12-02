import assert from 'node:assert/strict'
import { once } from 'node:events'
import { test } from 'node:test'
import { bancoIsolado, SENHA_TESTE } from './isolamento.fixture.mjs'
import { executarPrisma } from '../scripts/prisma.mjs'
import { conferirCopia, reverterParaLegado, aplicarGrants } from '../scripts/banco/isolamento.mjs'
import { createOutboxRepository } from '../dist/shared/alertas/outbox.repository.js'
import { createAlertasRepository } from '../dist/shared/alertas/alertas.repository.js'
import { createAlertasService } from '../dist/shared/alertas/alertas.service.js'
import { createClienteAlertas } from '../dist/shared/alertas/cliente.js'
import { createWorkerApp } from '../dist/shared/alertas/app.js'
import { createApp as alagamento } from '../dist/api-alagamento-inundacao/app.js'
import { createApp as qualidade } from '../dist/api-qualidade-do-ar/app.js'
import { createApp as transito } from '../dist/api-transito-e-transporte/app.js'

const enabled=Boolean(process.env.TEST_ADMIN_DATABASE_URL)
async function server(app,servidores){const s=app.listen(0,'127.0.0.1');await once(s,'listening');servidores.push(s);return 'http://127.0.0.1:'+s.address().port}
test('PostgreSQL: isolamento, migracao com legado, leases concorrentes, APIs e retorno sem perder dados',{skip:!enabled},async t=>{
 const f=await bancoIsolado(t);await f.preparar();const c=f.clients()
 const servidores=[]
 t.after(()=>Promise.all(servidores.map(s=>new Promise(resolve=>{s.close(resolve);s.closeAllConnections()}))))
 assert.equal((await conferirCopia(f.db)).length,10)
 // Os init containers verificam migrations com runtime somente leitura, sem credencial administrativa.
 for(const [folder,schema]of [['alagamento','alagamento'],['qualidade-ar','qualidade_ar'],['transito','transito'],['alertas','alertas']]){
  const connection=new URL(f.url);connection.username='aps_'+schema;connection.password=SENHA_TESTE;connection.searchParams.set('schema',schema)
  const anterior=process.env.DATABASE_URL;process.env.DATABASE_URL=connection.toString()
  try{await executarPrisma('status',folder)}finally{if(anterior===undefined)delete process.env.DATABASE_URL;else process.env.DATABASE_URL=anterior}
 }
 for(const [schema,client]of [['alagamento',c.alagamento],['qualidade_ar',c.qualidade],['transito',c.transito],['alertas',c.alertas]]){
  for(const other of ['alagamento','qualidade_ar','transito','alertas'].filter(s=>s!==schema)){
   const table=other==='alertas'?'Alerta':'TarefaAlerta'
   await assert.rejects(client.$queryRawUnsafe(`SELECT * FROM "${other}"."${table}"`))
   await assert.rejects(client.$executeRawUnsafe(`DELETE FROM "${other}"."${table}"`))
  }
  await assert.rejects(client.$queryRawUnsafe('SELECT * FROM "public"."Alerta"'))
  await assert.rejects(client.$executeRawUnsafe(`CREATE TABLE "${schema}"."nao_autorizada" (id int)`))
  await assert.rejects(client.$executeRawUnsafe('CREATE TABLE public.nao_autorizada (id int)'))
  await assert.rejects(client.$executeRawUnsafe(`DELETE FROM "${schema}"."_prisma_migrations"`))
 }
 const repo=createAlertasRepository(c.alertas),service=createAlertasService(repo)
 const workerUrl=await server(createWorkerApp(service,()=>repo.verificarConexao()),servidores)
 const definitions=[
  {app:alagamento,db:c.alagamento,dominio:'ALAGAMENTO',rota:'alagamento',sensor:'sensorAlagamento',model:'alagamento',tipos:[['NIVEL_CORREGO','nivelCorregoCm',181],['PLUVIOMETRO','chuvaAcumuladaMm',12],['NIVEL_VIA','nivelAguaViaCm',5]]},
  {app:qualidade,db:c.qualidade,dominio:'QUALIDADE_AR',rota:'qualidade-ar',sensor:'sensorQualidadeAr',model:'qualidadeAr',extra:{estacao:'Centro'},tipos:[['MP25','mp25',41],['CO','co',1],['NO2','no2',12],['TEMPERATURA','temperatura',27]]},
  {app:transito,db:c.transito,dominio:'TRANSITO',rota:'transito',sensor:'sensorTransito',model:'transito',tipos:[['RADAR','velocidade',50],['GPS','posicao','-23.5,-46.6'],['OCUPACAO','ocupacao',0.9]]}
 ]
 for(const d of definitions){
  d.url=await server(d.app(d.db,undefined,createClienteAlertas(workerUrl)),servidores)
  const send=async(path,body)=>{const r=await fetch(d.url+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return [r.status,await r.json()]}
  for(const [tipo,campo,valor]of d.tipos){
   const body={nome:'novo-'+tipo,tipo,...d.extra},[status,sensor]=await send('/send/sensor',body);assert.equal(status,201)
   assert.equal((await send('/send/sensor',body))[0],409)
   const leitura={sensorId:sensor.id,timestamp:'2026-01-01T12:00:00.123Z',[campo]:valor}
   assert.equal((await send('/send/'+d.rota,{...leitura,timestamp:'sem-fuso'}))[0],400)
   assert.equal((await send('/send/'+d.rota,{...leitura,sensorId:2147483647}))[0],404)
   const [code,r]=await send('/send/'+d.rota,leitura);assert.equal(code,201);assert.ok(r.id>0);assert.equal(r.timestamp,leitura.timestamp)
   if(d.dominio==='ALAGAMENTO')assert.ok(r.id>1000,'Não reutilizar posições de sequence consumidas no legado')
   assert.equal(r.sensor.id,sensor.id)
   const tarefa=await d.db.tarefaAlerta.findUnique({where:{dominio_leituraId:{dominio:d.dominio,leituraId:r.id}}})
   assert.equal(Boolean(tarefa),['NIVEL_CORREGO','MP25','OCUPACAO'].includes(tipo))
  }
  assert.equal((await fetch(d.url+'/health/ready')).status,200)
 }
 const {createLeiturasRepository:repoQualidade}=await import('../dist/api-qualidade-do-ar/repositories/leituras.repository.js')
 const medias=await repoQualidade(c.qualidade).mediasPorEstacao(new Date('2026-01-01T00:00:00Z'),new Date('2026-01-02T00:00:00Z'))
 assert.deepEqual(medias,[{estacao:'Centro',quantidade:1,mediaMp25:41},{estacao:'Estação Centro',quantidade:1,mediaMp25:40}])
 const outbox=createOutboxRepository(c.alagamento,'ALAGAMENTO')
 const [a,b]=await Promise.all([outbox.reservar(),outbox.reservar()]);assert.ok(a&&b);assert.notEqual(a.id,b.id)
 assert.equal(await outbox.confirmar(a.id,'token-antigo'),0)
 await f.db.$executeRawUnsafe('UPDATE "alagamento"."TarefaAlerta" SET "publicacaoAte" = CURRENT_TIMESTAMP - INTERVAL \'1 second\' WHERE "id" = $1',a.id)
 const retomada=await outbox.reservar();assert.equal(retomada.id,a.id);assert.notEqual(retomada.publicacaoToken,a.publicacaoToken)
 assert.equal(await outbox.confirmar(a.id,a.publicacaoToken),0)
 await outbox.liberar(a.id,retomada.publicacaoToken);await outbox.liberar(b.id,b.publicacaoToken)
 // Reprocessamento de mensagem antiga preserva o ID e o limite do alerta já migrado.
 const evento={dominio:'ALAGAMENTO',leituraId:17,sensorId:7,valor:180,timestamp:new Date('2026-01-01T12:00:00.123Z')}
 await service.processar(evento);await service.processar(evento)
 assert.equal((await repo.listar('ALAGAMENTO')).filter(a=>a.leituraId===17).length,1)
 assert.equal((await repo.listar('ALAGAMENTO')).find(a=>a.leituraId===17).id,5)
 const response=await fetch(definitions[0].url+'/get/alertas');assert.equal(response.status,200);assert.equal((await response.json())[0].dominio,'ALAGAMENTO')
 // Migration posterior: tabela nova fica fechada até grants, sem acesso entre schemas.
 await f.db.$transaction(async tx=>{await tx.$executeRawUnsafe('SET LOCAL ROLE aps_migracao');await tx.$executeRawUnsafe('CREATE TABLE "alagamento"."TabelaFutura" (id int)')})
 await assert.rejects(c.alagamento.$queryRawUnsafe('SELECT * FROM "alagamento"."TabelaFutura"'))
 await aplicarGrants(f.db,'alagamento');assert.deepEqual(await c.alagamento.$queryRawUnsafe('SELECT * FROM "alagamento"."TabelaFutura"'),[])
 await assert.rejects(c.qualidade.$queryRawUnsafe('SELECT * FROM "alagamento"."TabelaFutura"'))
 // Retorno reconcilia novos IDs públicos; tarefas locais colidentes usam a chave de negócio.
 const antes=await f.db.$queryRawUnsafe('SELECT count(*)::int AS n FROM "public"."Alagamento"')
 await reverterParaLegado(f.db)
 const depois=await f.db.$queryRawUnsafe('SELECT count(*)::int AS n FROM "public"."Alagamento"')
 assert.ok(depois[0].n>antes[0].n)
 const [dup]=await f.db.$queryRawUnsafe('SELECT count(*)::int AS n FROM (SELECT "dominio","leituraId" FROM "public"."TarefaAlerta" GROUP BY "dominio","leituraId" HAVING count(*)>1) t');assert.equal(dup.n,0)
 const [sequences]=await f.db.$queryRawUnsafe('SELECT nextval(pg_get_serial_sequence(\'public."Alagamento"\',\'id\'))::int AS proximo, (SELECT MAX(id) FROM public."Alagamento")::int AS maximo');assert.ok(sequences.proximo>sequences.maximo)
})
test('PostgreSQL: instalacao vazia e rollback atomico da leitura se a outbox falhar',{skip:!enabled},async t=>{
 const f=await bancoIsolado(t);await f.preparar(false);const c=f.clients()
 assert.deepEqual(await c.alertas.alerta.findMany(),[])
 const sensor=await c.alagamento.sensorAlagamento.create({data:{nome:'atomicidade',tipo:'NIVEL_CORREGO'}})
 const {createLeiturasRepository}=await import('../dist/api-alagamento-inundacao/repositories/leituras.repository.js')
 const fake={$transaction:fn=>c.alagamento.$transaction(tx=>fn({alagamento:tx.alagamento,tarefaAlerta:{create:async()=>{throw Error('falha no trabalho')}}}))}
 await assert.rejects(createLeiturasRepository(fake).criar({sensorId:sensor.id,timestamp:new Date(),nivelCorregoCm:180}))
 assert.equal(await c.alagamento.alagamento.count(),0)
 await assert.rejects(c.alagamento.alagamento.create({data:{sensorId:sensor.id,timestamp:new Date()}}))
 await assert.rejects(c.alagamento.tarefaAlerta.create({data:{dominio:'TRANSITO',leituraId:1,sensorId:1,valor:1,timestamp:new Date()}}))
})
