import { setTimeout as aguardar } from 'node:timers/promises'
import { abrirConsumidor, type ConsumidorFila } from './fila.js'
import { createAlertasService, type Limites } from './alertas.service.js'
import type { AlertasRepository } from './alertas.repository.js'

export function iniciarWorker(repository: AlertasRepository, url: string, limites: Limites, conectar = abrirConsumidor) {
  const service = createAlertasService(repository, limites)
  let encerrando = false, fila: ConsumidorFila | undefined
  const execucao = (async () => {
    while (!encerrando) {
      try {
        fila = await conectar(url, evento => service.processar(evento))
        while (!encerrando && fila.ativa) await aguardar(1000)
      } catch { console.error('Worker aguardando banco ou fila; nova tentativa em um segundo.') }
      finally { await fila?.fechar().catch(() => {}); fila = undefined }
      if (!encerrando) await aguardar(1000)
    }
  })()
  return {
    async verificarConexao() {
      if (encerrando || !fila?.ativa) throw new Error('Worker indisponivel')
      await repository.verificarConexao(); await fila.verificarConexao()
    },
    async fechar() { encerrando = true; await execucao }
  }
}
