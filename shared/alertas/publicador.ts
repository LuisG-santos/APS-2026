import { setTimeout as aguardar } from 'node:timers/promises'
import { abrirPublicador, type PublicadorFila } from './fila.js'
import type { OutboxRepository } from './outbox.repository.js'
import type { EventoAlerta } from './contracts.js'

export async function publicarUma(repository: OutboxRepository, enviar: (evento: EventoAlerta) => Promise<void>) {
  const tarefa = await repository.reservar()
  if (!tarefa) return false
  try {
    if (tarefa.dominio !== repository.dominio) throw new Error('Tarefa de outro dominio')
    const { leituraId, sensorId, valor, timestamp } = tarefa
    await enviar({ dominio: repository.dominio, leituraId, sensorId, valor, timestamp })
    await repository.confirmar(tarefa.id, tarefa.publicacaoToken)
    return true
  } catch (error) {
    // Mesmo se liberar falhar, o lease expira pelo relógio do banco.
    await repository.liberar(tarefa.id, tarefa.publicacaoToken).catch(() => {})
    throw error
  }
}
export function iniciarPublicador(repository: OutboxRepository, url: string, conectar = abrirPublicador) {
  let encerrando = false, fila: PublicadorFila | undefined
  const execucao = (async () => {
    while (!encerrando) {
      try {
        fila = await conectar(url)
        while (!encerrando && fila.ativa) {
          const publicou = await publicarUma(repository, evento => fila!.publicar(evento))
          if (!publicou) await aguardar(1000)
        }
      } catch { console.error('Publicador aguardando banco ou fila; tarefas permanecem salvas.') }
      finally { await fila?.fechar().catch(() => {}); fila = undefined }
      if (!encerrando) await aguardar(1000)
    }
  })()
  return { async fechar() { encerrando = true; await execucao } }
}
