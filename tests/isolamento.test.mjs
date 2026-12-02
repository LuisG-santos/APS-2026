import assert from 'node:assert/strict'
import { once, EventEmitter } from 'node:events'
import { test } from 'node:test'
import { createClienteAlertas } from '../dist/shared/alertas/cliente.js'
import { createWorkerApp } from '../dist/shared/alertas/app.js'
import { createApp as alagamento } from '../dist/api-alagamento-inundacao/app.js'
import { createApp as qualidade } from '../dist/api-qualidade-do-ar/app.js'
import { createApp as transito } from '../dist/api-transito-e-transporte/app.js'
import { createOutboxRepository } from '../dist/shared/alertas/outbox.repository.js'
import { publicarUma, iniciarPublicador } from '../dist/shared/alertas/publicador.js'
import { validarUrlRuntime } from '../dist/shared/database.js'
import { abrirPublicador, abrirConsumidor } from '../dist/shared/alertas/fila.js'

const evento = { dominio:'ALAGAMENTO',leituraId:10,sensorId:2,valor:180,timestamp:new Date('2026-01-01T12:00:00.123Z') }
const alerta = { ...evento,id:1,limite:150,timestamp:evento.timestamp.toISOString(),createdAt:'2026-01-01T12:01:00.000Z' }
async function servidor(t, app) {
 const s=app.listen(0,'127.0.0.1');await once(s,'listening')
 t.after(()=>new Promise(resolve=>{s.close(resolve);s.closeAllConnections()}))
 return 'http://127.0.0.1:'+s.address().port
}
test('HTTP interno: dominios, datas, lista vazia, falha, liveness/readiness e proxy sem SQL',async t=>{
 let falhar=false,ready=true;const chamadas=[]
 t.mock.method(console,'error',()=>{})
 const worker=createWorkerApp({listar:async dominio=>{chamadas.push(dominio);if(falhar)throw Error('banco');return dominio==='ALAGAMENTO'?[{...evento,id:1,limite:150,createdAt:new Date(alerta.createdAt)}]:[]}},async()=>{if(!ready)throw Error('fila')})
 const base=await servidor(t,worker),client=createClienteAlertas(base)
 assert.deepEqual(await client.listar('ALAGAMENTO'),[alerta]);assert.deepEqual(await client.listar('TRANSITO'),[])
 assert.equal((await fetch(base+'/interno/alertas/OUTRO')).status,400)
 ready=false;assert.equal((await fetch(base+'/health/ready')).status,503);assert.equal((await fetch(base+'/health/live')).status,200)
 for(const [createApp,dominio] of [[alagamento,'ALAGAMENTO'],[qualidade,'QUALIDADE_AR'],[transito,'TRANSITO']]){
  const prisma=new Proxy({}, {get(_t,key){if(key==='alerta')throw Error('A API tentou consultar banco do worker');return undefined}})
  const api=await servidor(t,createApp(prisma,undefined,client));const r=await fetch(api+'/get/alertas?dominio=OUTRO')
  assert.equal(r.status,200);assert.ok(r.headers.get('x-pod'));await r.json();assert.equal(chamadas.at(-1),dominio)
  falhar=true;const erro=await fetch(api+'/get/alertas');assert.equal(erro.status,500);assert.deepEqual(await erro.json(),{error:'erro ao consultar os alertas'});falhar=false
 }
})
test('cliente: rejeita status/body/IDs/datas e dominio errado; nao transforma erro em lista vazia',async()=>{
 for(const body of [{},null,[{...alerta,dominio:'TRANSITO'}],[{...alerta,id:0}],[{...alerta,valor:'180'}],[{...alerta,limite:-1}],[{...alerta,createdAt:'sem-fuso'}]]){
  await assert.rejects(createClienteAlertas('http://worker',async()=>new Response(JSON.stringify(body))).listar('ALAGAMENTO'))
 }
 await assert.rejects(createClienteAlertas('http://worker',async()=>new Response('falha',{status:500})).listar('ALAGAMENTO'))
 await assert.rejects(createClienteAlertas('http://worker',async()=>new Response('nao-json')).listar('ALAGAMENTO'))
 assert.throws(()=>createClienteAlertas('file:///tmp/alertas'))
 let abortou=false
 const lento=(_url,{signal})=>new Promise((_resolve,reject)=>signal.addEventListener('abort',()=>{abortou=true;reject(Error('timeout'))}))
 await assert.rejects(createClienteAlertas('http://worker',lento,10).listar('ALAGAMENTO'));assert.equal(abortou,true)
 const c=createClienteAlertas('http://worker',async()=>{throw Error('conexao')});await assert.rejects(c.listar('ALAGAMENTO'))
})
test('outbox: SQL parametrizado, schema fixo, reserva curta e token obrigatorio para remover/liberar',async()=>{
 const chamadas=[];let vazia=false
 const db={$queryRawUnsafe:async(sql,...args)=>{chamadas.push({sql,args});return vazia?[]:[{...evento,id:4,publicacaoToken:args[0]}]},$executeRawUnsafe:async(sql,...args)=>{chamadas.push({sql,args});return 0}}
 const r=createOutboxRepository(db,'ALAGAMENTO'),t=await r.reservar()
 assert.match(chamadas[0].sql,/"alagamento"\."TarefaAlerta"/);assert.match(chamadas[0].sql,/SKIP LOCKED/);assert.match(chamadas[0].sql,/15 seconds/)
 assert.equal(chamadas[0].sql.includes(t.publicacaoToken),false)
 await r.confirmar(4,t.publicacaoToken);assert.deepEqual(chamadas.at(-1).args,[4,t.publicacaoToken]);assert.match(chamadas.at(-1).sql,/AND "publicacaoToken" = \$2/)
 await r.liberar(4,t.publicacaoToken);assert.match(chamadas.at(-1).sql,/publicacaoAte/)
 vazia=true;assert.equal(await r.reservar(),null);assert.throws(()=>createOutboxRepository(db,'public;DROP TABLE'))
})
test('publicacao: confirmacao precede remocao; falha preserva tarefa e permite reentrega',async()=>{
 const ordem=[],tarefa={...evento,id:4,publicacaoToken:'reserva-1'}
 const repo={dominio:'ALAGAMENTO',reservar:async()=>tarefa,confirmar:async()=>{ordem.push('remover');return 1},liberar:async()=>{ordem.push('liberar');return 1}}
 assert.equal(await publicarUma(repo,async data=>{assert.deepEqual(data,evento);ordem.push('confirmado')}),true)
 assert.deepEqual(ordem,['confirmado','remover']);ordem.length=0
 await assert.rejects(publicarUma(repo,async()=>{throw Error('broker')}));assert.deepEqual(ordem,['liberar'])
 ordem.length=0;repo.confirmar=async()=>{throw Error('commit apos confirmar')}
 await assert.rejects(publicarUma(repo,async()=>ordem.push('confirmado')));assert.deepEqual(ordem,['confirmado','liberar'])
 repo.liberar=async()=>{throw Error('db fora')};await assert.rejects(publicarUma(repo,async()=>{throw Error('broker')}))
 assert.equal(await publicarUma({...repo,reservar:async()=>null},async()=>assert.fail('nao deve enviar')),false)
 await assert.rejects(publicarUma({...repo,reservar:async()=>({...tarefa,dominio:'TRANSITO'})},async()=>assert.fail('dominio errado')))
})
test('runtime: rejeita credencial administrativa e schema alheio',()=>{
 for(const [schema,role] of [['alagamento','aps_alagamento'],['qualidade_ar','aps_qualidade_ar'],['transito','aps_transito'],['alertas','aps_alertas']]){
  assert.ok(validarUrlRuntime(`postgresql://${role}:exemplo@db/aps?schema=${schema}`,schema))
  assert.throws(()=>validarUrlRuntime(`postgresql://postgres:exemplo@db/aps?schema=${schema}`,schema))
  assert.throws(()=>validarUrlRuntime(`postgresql://${role}:exemplo@db/aps?schema=public`,schema))
 }
})

function brokerSimulado(){
 const conexao=new EventEmitter(),canal=new EventEmitter(),chamadas=[]
 let entregar,confirmar=async()=>{},pending
 conexao.close=async()=>{chamadas.push('close');conexao.emit('close')}
 conexao.createConfirmChannel=async()=>{chamadas.push('confirmChannel');return canal}
 conexao.createChannel=async()=>{chamadas.push('consumerChannel');return canal}
 canal.assertQueue=async nome=>{chamadas.push('declare:'+nome);return {queue:nome}}
 canal.prefetch=async n=>chamadas.push('prefetch:'+n)
 canal.consume=async(_q,fn,opts)=>{assert.equal(opts.noAck,false);entregar=fn;return {consumerTag:'teste'}}
 canal.cancel=async()=>chamadas.push('cancel')
 canal.checkQueue=async()=>({messageCount:0})
 canal.ack=()=>chamadas.push('ack')
 canal.nack=(_m,_all,requeue)=>chamadas.push('nack:'+requeue)
 canal.sendToQueue=(_q,body,opts)=>{pending={body:JSON.parse(body),opts};chamadas.push('send');return true}
 canal.waitForConfirms=()=>confirmar()
 return {conexao,canal,chamadas,get pending(){return pending},conectar:async()=>conexao,
  entregar:body=>entregar({content:Buffer.from(body)}),confirma:fn=>{confirmar=fn}}
}
test('AMQP publicador: nao declara/consome filas, espera confirmacao e rejeita basic.return',async()=>{
 const b=brokerSimulado();let confirmar
 b.confirma(()=>new Promise(resolve=>{confirmar=resolve}))
 const p=await abrirPublicador('amqp://teste',b.conectar),envio=p.publicar(evento)
 assert.equal(b.chamadas.includes('consumerChannel'),false)
 assert.equal(b.chamadas.some(c=>c.startsWith('declare:')),false)
 assert.equal(b.pending.opts.persistent,true);assert.equal(b.pending.opts.mandatory,true);assert.equal(b.pending.opts.messageId,'ALAGAMENTO:10')
 await assert.rejects(p.publicar(evento)) // Um canal serial não mistura confirmações/retornos.
 b.canal.emit('return');confirmar();await assert.rejects(envio)
 b.confirma(async()=>{});await p.publicar(evento)
 await p.fechar();assert.equal(p.ativa,false)
})
test('AMQP consumidor: ACK somente apos persistencia, invalido vai a DLQ e falha permite reentrega',async()=>{
 const b=brokerSimulado();let terminar,erro=false
 const processar=()=>erro?Promise.reject(Error('banco')):new Promise(resolve=>{terminar=resolve})
 const c=await abrirConsumidor('amqp://teste',processar,b.conectar)
 assert.ok(b.chamadas.includes('prefetch:1'));assert.equal(b.chamadas.includes('confirmChannel'),false)
 b.entregar(JSON.stringify({versao:1,...evento}));assert.equal(b.chamadas.includes('ack'),false)
 terminar(null);await new Promise(r=>setImmediate(r));assert.ok(b.chamadas.includes('ack'))
 const log=console.error;console.error=()=>{}
 try{
  b.entregar('json invalido');await new Promise(r=>setImmediate(r));assert.ok(b.chamadas.includes('nack:false'))
  erro=true;b.entregar(JSON.stringify({versao:1,...evento}));await new Promise(r=>setTimeout(r,1050));assert.ok(b.chamadas.includes('nack:true'))
 }finally{console.error=log;await c.fechar()}
})
test('publicador em processo: erro de conexao nao derruba a API e encerramento finaliza o laco',async()=>{
 const log=console.error;console.error=()=>{}
 try{
  const p=iniciarPublicador({},'amqp://teste',async()=>{throw Error('broker fora')})
  await p.fechar()
 }finally{console.error=log}
})
