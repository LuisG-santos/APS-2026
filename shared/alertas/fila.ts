import { connect } from 'amqplib'
import type { ConsumeMessage } from 'amqplib'
import { setTimeout as aguardar } from 'node:timers/promises'
import { lerEvento } from './alertas.service.js'
import type { EventoAlerta } from './contracts.js'
export const NOME_FILA = 'aps.alertas.v1'
export const FILA_INVALIDOS = 'aps.alertas.invalidos.v1'

async function abrirConexao(url: string, conectar = connect) {
  const conexao = await conectar(url, { timeout: 3000 })
  let ativa = true, bloqueada = false
  const falha = () => { ativa = false }
  conexao.on('error', falha); conexao.on('close', falha)
  conexao.on('blocked', () => { bloqueada = true }); conexao.on('unblocked', () => { bloqueada = false })
  async function comPrazo<T>(operacao: Promise<T>): Promise<T> {
    let timer: ReturnType<typeof setTimeout> | undefined
    try {
      return await Promise.race([operacao, new Promise<never>((_resolve, reject) => {
        timer = setTimeout(() => { falha(); void conexao.close().catch(() => {}); reject(new Error('Timeout da fila')) }, 5000)
      })])
    } finally { clearTimeout(timer) }
  }
  return { conexao, comPrazo, falha, get ativa() { return ativa && !bloqueada },
    async fechar() { falha(); await comPrazo(conexao.close()).catch(() => {}) } }
}
export async function abrirPublicador(url: string, conectar = connect) {
  const c = await abrirConexao(url, conectar)
  try {
    const canal = await c.comPrazo(c.conexao.createConfirmChannel())
    canal.on('error', c.falha); canal.on('close', c.falha)
    let retornada = false, enviando = false
    canal.on('return', () => { retornada = true })
    return {
      get ativa() { return c.ativa },
      async publicar(evento: EventoAlerta) {
        if (!c.ativa || enviando) throw new Error('Publicador indisponivel ou ocupado')
        enviando = true; retornada = false
        try {
          // Só o consumidor provisiona filas. Ausência de rota gera basic.return e preserva a tarefa.
          canal.sendToQueue(NOME_FILA, Buffer.from(JSON.stringify({ versao: 1, ...evento })), {
            persistent: true, mandatory: true, contentType: 'application/json', messageId: `${evento.dominio}:${evento.leituraId}`
          })
          await c.comPrazo(canal.waitForConfirms())
          if (retornada) throw new Error('Fila nao recebeu o evento')
        } finally { enviando = false }
      },
      fechar: c.fechar
    }
  } catch (error) { await c.fechar(); throw error }
}
export type PublicadorFila = Awaited<ReturnType<typeof abrirPublicador>>

export async function abrirConsumidor(url: string, processar: (evento: EventoAlerta) => Promise<unknown>, conectar = connect) {
  const c = await abrirConexao(url, conectar)
  try {
    const canal = await c.comPrazo(c.conexao.createChannel())
    canal.on('error', c.falha); canal.on('close', c.falha)
    await c.comPrazo(canal.assertQueue(FILA_INVALIDOS, { durable: true }))
    await c.comPrazo(canal.assertQueue(NOME_FILA, { durable: true, deadLetterExchange: '', deadLetterRoutingKey: FILA_INVALIDOS }))
    await c.comPrazo(canal.prefetch(1))
    const emProcessamento = new Set<Promise<void>>()
    async function tratar(mensagem: ConsumeMessage) {
      let evento: EventoAlerta
      try { evento = lerEvento(mensagem.content.toString('utf8')) }
      catch { canal.nack(mensagem, false, false); console.error('Evento invalido encaminhado para a fila de invalidos.'); return }
      try {
        await processar(evento)
        canal.ack(mensagem)
      } catch {
        console.error('Falha ao processar alerta; a mensagem sera tentada novamente.')
        await aguardar(1000)
        if (c.ativa) canal.nack(mensagem, false, true)
      }
    }
    const { consumerTag } = await c.comPrazo(canal.consume(NOME_FILA, mensagem => {
      if (!mensagem) { c.falha(); return }
      const tarefa = tratar(mensagem).catch(c.falha)
      emProcessamento.add(tarefa)
      void tarefa.finally(() => emProcessamento.delete(tarefa))
    }, { noAck: false }))
    return {
      get ativa() { return c.ativa },
      async verificarConexao() { if (!c.ativa) throw new Error('Fila indisponivel'); await c.comPrazo(canal.checkQueue(NOME_FILA)) },
      async fechar() {
        try { await c.comPrazo(canal.cancel(consumerTag)); await c.comPrazo(Promise.all(emProcessamento)) }
        catch { /* Mensagens sem ACK serão devolvidas quando a conexão fechar. */ }
        await c.fechar()
      }
    }
  } catch (error) { await c.fechar(); throw error }
}
export type ConsumidorFila = Awaited<ReturnType<typeof abrirConsumidor>>
