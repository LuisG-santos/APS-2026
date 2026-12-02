import assert from 'node:assert/strict'
import { test } from 'node:test'
import { bancoIsolado } from './isolamento.fixture.mjs'
import { createOutboxRepository } from '../dist/shared/alertas/outbox.repository.js'
import { publicarUma } from '../dist/shared/alertas/publicador.js'
import { createAlertasRepository } from '../dist/shared/alertas/alertas.repository.js'
import { carregarLimites } from '../dist/shared/alertas/alertas.service.js'
import { iniciarWorker } from '../dist/shared/alertas/worker.js'
import { abrirPublicador, NOME_FILA, FILA_INVALIDOS } from '../dist/shared/alertas/fila.js'
import { connect } from 'amqplib'

async function esperar(fn){for(let i=0;i<150;i++){if(await fn())return;await new Promise(r=>setTimeout(r,100))}throw Error('Timeout na integracao da fila')}
test('PostgreSQL + RabbitMQ exclusivos: publicar outboxes, reentrega e alerta idempotente',{
 skip:!(process.env.TEST_ADMIN_DATABASE_URL&&process.env.TEST_RABBITMQ_URL)
},async t=>{
 const f=await bancoIsolado(t);await f.preparar();const c=f.clients(),url=process.env.TEST_RABBITMQ_URL
 const conexao=await connect(url);conexao.on('error',()=>{});const canal=await conexao.createConfirmChannel();canal.on('error',()=>{})
 await canal.assertQueue(FILA_INVALIDOS,{durable:true});await canal.assertQueue(NOME_FILA,{durable:true,deadLetterExchange:'',deadLetterRoutingKey:FILA_INVALIDOS})
 // URL deve apontar para broker/vhost de testes exclusivo: nunca usa RABBITMQ_URL de produção.
 await canal.purgeQueue(NOME_FILA);await canal.purgeQueue(FILA_INVALIDOS)
 const repo=createAlertasRepository(c.alertas);let falhou=false
 const worker=iniciarWorker({...repo,salvar:async(evento,limite)=>{if(!falhou){falhou=true;throw Error('falha transitória')}return repo.salvar(evento,limite)}},url,carregarLimites({}))
 let publicador
 try{
  await esperar(async()=>{try{await worker.verificarConexao();return true}catch{return false}})
  publicador=await abrirPublicador(url)
  for(const [client,dominio]of [[c.alagamento,'ALAGAMENTO'],[c.qualidade,'QUALIDADE_AR'],[c.transito,'TRANSITO']]){
   const outbox=createOutboxRepository(client,dominio)
   assert.equal(await publicarUma(outbox,e=>publicador.publicar(e)),true)
   assert.equal(await client.tarefaAlerta.count(),0)
  }
  await esperar(async()=>(await c.alertas.alerta.count())===3)
  const evento={versao:1,dominio:'ALAGAMENTO',leituraId:17,sensorId:7,valor:180,timestamp:'2026-01-01T12:00:00.123Z'}
  for(let i=0;i<2;i++)canal.sendToQueue(NOME_FILA,Buffer.from(JSON.stringify(evento)),{persistent:true})
  canal.sendToQueue(NOME_FILA,Buffer.from('invalido'),{persistent:true});await canal.waitForConfirms()
  await esperar(async()=>(await canal.checkQueue(FILA_INVALIDOS)).messageCount===1)
  assert.equal(await c.alertas.alerta.count(),3);assert.equal(falhou,true)
 }finally{await publicador?.fechar();await worker.fechar();await conexao.close()}
})
