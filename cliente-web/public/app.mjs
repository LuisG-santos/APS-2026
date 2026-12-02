export const DOMINIOS = {
  alagamento: { nome: 'Alagamento e inundação', alerta: 'ALAGAMENTO', unidadeAlerta: 'cm', medidas: {
    NIVEL_CORREGO: ['nivelCorregoCm', 'Nível do córrego', 'cm'], PLUVIOMETRO: ['chuvaAcumuladaMm', 'Chuva em 60 min', 'mm'], NIVEL_VIA: ['nivelAguaViaCm', 'Nível na via', 'cm']
  } },
  'qualidade-ar': { nome: 'Qualidade do ar', alerta: 'QUALIDADE_AR', unidadeAlerta: 'µg/m³', medidas: {
    MP25: ['mp25', 'PM2.5', 'µg/m³'], CO: ['co', 'CO', 'ppm'], NO2: ['no2', 'NO₂', 'µg/m³'], TEMPERATURA: ['temperatura', 'Temperatura', '°C']
  } },
  transito: { nome: 'Trânsito e transporte', alerta: 'TRANSITO', unidadeAlerta: 'fração', medidas: {
    RADAR: ['velocidade', 'Velocidade', 'km/h'], GPS: ['posicao', 'Posição', 'latitude,longitude'], OCUPACAO: ['ocupacao', 'Ocupação', 'fração']
  } }
}
export const MAX_LINHAS = 100
const TITULOS = { sensores: 'Sensores cadastrados', leituras: 'Leituras salvas', alertas: 'Alertas gerados' }
const idValido = n => Number.isInteger(n) && n > 0 && n <= 2147483647
const texto = s => typeof s === 'string' && s.trim().length > 0
function data(s) {
  if (typeof s !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$/.test(s)) return false
  const d = new Date(s)
  return Number.isFinite(d.getTime()) && d.toISOString() === s
}
const registro = o => o !== null && typeof o === 'object' && !Array.isArray(o)

export function caminhoConsulta(dominio, recurso) {
  if (!Object.hasOwn(DOMINIOS, dominio) || !Object.hasOwn(TITULOS, recurso)) throw new Error('Consulta inválida')
  return `/${dominio}/get/${recurso === 'leituras' ? dominio : recurso}`
}

function sensorValido(s, dominio) {
  return registro(s) && idValido(s.id) && texto(s.nome) && Object.hasOwn(DOMINIOS[dominio].medidas, s.tipo) && data(s.createdAt) && (dominio !== 'qualidade-ar' || texto(s.estacao))
}

export function validarLista(lista, dominio, recurso) {
  caminhoConsulta(dominio, recurso)
  if (!Array.isArray(lista)) return false
  return lista.every(item => {
    if (recurso === 'sensores') return sensorValido(item, dominio)
    if (!registro(item) || !idValido(item.id) || !idValido(item.sensorId) || !data(item.timestamp) || !data(item.createdAt)) return false
    if (recurso === 'alertas') return item.dominio === DOMINIOS[dominio].alerta && idValido(item.leituraId) && Number.isFinite(item.valor) && Number.isFinite(item.limite) && item.limite >= 0
    if (!sensorValido(item.sensor, dominio) || item.sensorId !== item.sensor.id) return false
    const [campo] = DOMINIOS[dominio].medidas[item.sensor.tipo]
    return (campo === 'posicao' ? texto(item[campo]) : Number.isFinite(item[campo])) && Object.values(DOMINIOS[dominio].medidas).every(([outro]) => outro === campo || item[outro] === null)
  })
}

export function ordenarLista(lista, recurso) {
  return [...lista].sort((a, b) => recurso === 'sensores' ? a.nome.localeCompare(b.nome, 'pt-BR') || a.id - b.id : new Date(b.timestamp) - new Date(a.timestamp) || b.id - a.id)
}

function formatarData(s) {
  return new Intl.DateTimeFormat('pt-BR', { dateStyle: 'short', timeStyle: 'medium' }).format(new Date(s))
}
// Mantém a precisão recebida, inclusive em valores muito próximos do limite do alerta.
function numero(n) { return String(n).replace('.', ',') }

function montarTabela(doc, lista, dominio, recurso) {
  const medidas = DOMINIOS[dominio].medidas
  const formatarValor = valor => `${numero(valor)} ${DOMINIOS[dominio].unidadeAlerta}`
  let colunas
  if (recurso === 'sensores') {
    colunas = [['ID', r => r.id], ['Nome', r => r.nome], ['Tipo', r => r.tipo], ...(dominio === 'qualidade-ar' ? [['Estação', r => r.estacao]] : []), ['Cadastro', r => formatarData(r.createdAt), 'data']]
  } else if (recurso === 'leituras') {
    colunas = [['ID', r => r.id], ['Sensor', r => `${r.sensor.nome} (#${r.sensorId})`], ['Tipo', r => r.sensor.tipo], ['Medida', r => {
      const [campo, label, unidade] = medidas[r.sensor.tipo]
      return `${label}: ${campo === 'posicao' ? r[campo] : numero(r[campo])} ${campo === 'posicao' ? '' : unidade}`.trim()
    }], ['Medição', r => formatarData(r.timestamp), 'data'], ['Gravação', r => formatarData(r.createdAt), 'data']]
  } else {
    colunas = [['ID', r => r.id], ['Sensor', r => `#${r.sensorId}`], ['Leitura', r => `#${r.leituraId}`], ['Valor', r => formatarValor(r.valor)], ['Limite usado', r => formatarValor(r.limite)], ['Medição', r => formatarData(r.timestamp), 'data'], ['Alerta gerado', r => formatarData(r.createdAt), 'data']]
  }
  const cabecalho = doc.createElement('tr')
  for (const [label] of colunas) { const th = doc.createElement('th'); th.scope = 'col'; th.textContent = label; cabecalho.append(th) }
  doc.querySelector('#colunas').replaceChildren(cabecalho)
  const linhas = doc.createDocumentFragment()
  for (const registro of lista.slice(0, MAX_LINHAS)) {
    const tr = doc.createElement('tr')
    for (const [, valor, classe] of colunas) {
      const td = doc.createElement('td'); td.textContent = String(valor(registro)); if (classe) td.className = classe; tr.append(td)
    }
    linhas.append(tr)
  }
  doc.querySelector('#linhas').replaceChildren(linhas)
}

export function iniciarCliente(doc = document, enviar = fetch, timeoutMs = 10000) {
  const dominioSelect = doc.querySelector('#dominio'), recursoSelect = doc.querySelector('#recurso')
  const atualizar = doc.querySelector('#atualizar'), estado = doc.querySelector('#estado')
  let anterior, sequencia = 0
  async function consultar() {
    const atual = ++sequencia
    anterior?.abort()
    const controller = new AbortController(); anterior = controller
    const dominio = dominioSelect.value, recurso = recursoSelect.value
    let excedeuTempo = false
    const timer = setTimeout(() => { excedeuTempo = true; controller.abort() }, timeoutMs)
    doc.querySelector('.resultados').setAttribute('aria-busy', 'true')
    doc.querySelector('#titulo-resultados').textContent = TITULOS[recurso]
    doc.querySelector('#descricao').textContent = `${DOMINIOS[dominio].nome} · ${recurso === 'sensores' ? 'Cadastro dos equipamentos.' : recurso === 'leituras' ? 'Medições mais recentes primeiro. Datas no horário deste dispositivo.' : 'Alertas mais recentes primeiro. Datas no horário deste dispositivo.'}`
    doc.querySelector('#legenda').textContent = `${TITULOS[recurso]} — ${DOMINIOS[dominio].nome}`
    doc.querySelector('#quantidade').textContent = ''
    doc.querySelector('#linhas').replaceChildren()
    for (const selector of ['#tabela-container', '#metadados', '#limite']) doc.querySelector(selector).hidden = true
    estado.className = 'estado'; estado.hidden = false; estado.textContent = 'Carregando dados…'
    atualizar.disabled = true
    try {
      const resposta = await enviar(caminhoConsulta(dominio, recurso), { signal: controller.signal, headers: { Accept: 'application/json' } })
      if (!resposta.ok) throw new Error(`Não foi possível concluir a consulta (HTTP ${resposta.status}). Tente atualizar os dados.`)
      if (!resposta.headers.get('content-type')?.includes('application/json')) throw new Error('A API retornou uma resposta fora do formato esperado.')
      const lista = await resposta.json()
      if (atual !== sequencia) return
      if (!validarLista(lista, dominio, recurso)) throw new Error('A API retornou dados fora do formato esperado.')
      const ordenada = ordenarLista(lista, recurso)
      doc.querySelector('#quantidade').textContent = `${lista.length} ${lista.length === 1 ? 'registro' : 'registros'}`
      if (!lista.length) estado.textContent = recurso === 'alertas' ? 'Nenhum alerta encontrado para este domínio.' : recurso === 'leituras' ? 'Nenhuma leitura encontrada para este domínio.' : 'Nenhum sensor cadastrado neste domínio.'
      else {
        montarTabela(doc, ordenada, dominio, recurso)
        estado.hidden = true; doc.querySelector('#tabela-container').hidden = false
      }
      const limite = doc.querySelector('#limite')
      limite.hidden = lista.length <= MAX_LINHAS
      limite.textContent = `Exibindo ${MAX_LINHAS} de ${lista.length} registros para manter a página leve. A API retorna a lista completa; esta limitação é apenas visual.`
      doc.querySelector('#horario').textContent = `Atualizado em ${formatarData(new Date().toISOString())}`
      const pod = resposta.headers.get('x-pod'), versao = resposta.headers.get('x-versao')
      doc.querySelector('#instancia').textContent = pod ? `Atendido por ${pod}${versao ? ' · ' + versao : ''}` : 'Identificação da instância não informada'
      doc.querySelector('#metadados').hidden = false
    } catch (erro) {
      if (atual !== sequencia) return
      estado.className = 'estado erro'
      estado.textContent = excedeuTempo ? 'A consulta demorou mais de 10 segundos. Tente atualizar os dados.' : erro instanceof TypeError ? 'Não foi possível conectar à API. Verifique sua conexão e tente novamente.' : erro instanceof SyntaxError ? 'A API retornou uma resposta fora do formato esperado.' : erro.message
    } finally {
      clearTimeout(timer)
      if (atual === sequencia) { atualizar.disabled = false; doc.querySelector('.resultados').setAttribute('aria-busy', 'false') }
    }
  }
  dominioSelect.addEventListener('change', consultar)
  recursoSelect.addEventListener('change', consultar)
  atualizar.addEventListener('click', consultar)
  void consultar()
}

if (typeof document !== 'undefined') iniciarCliente()
