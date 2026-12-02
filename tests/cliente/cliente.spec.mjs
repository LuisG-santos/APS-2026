import { test, expect } from '@playwright/test'
import { mkdir, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'

const dominios = ['alagamento', 'qualidade-ar', 'transito']
const evidencias = new URL('../../output/cliente/', import.meta.url)
async function configurar(request, dominio, valor) {
  const r = await request.post(`/${dominio}/__teste__/config`, { data: valor })
  expect(r.ok(), 'Utilize somente o laboratório de APIs simuladas APP-05').toBeTruthy()
}
test.beforeEach(async ({ request }) => {
  for (const d of dominios) await configurar(request, d, {})
  await mkdir(evidencias, { recursive: true })
})

test('consulta as nove rotas pelo gateway, mostra medidas e identifica o pod', async ({ page, baseURL }) => {
  const urls = []
  page.on('request', r => { if (r.url().includes('/get/')) urls.push({ metodo: r.method(), url: r.url() }) })
  await page.goto('/')
  for (const dominio of dominios) {
    let leituras
    await page.getByLabel('Domínio').selectOption(dominio)
    for (const recurso of ['sensores', 'leituras', 'alertas']) {
      const path = `/${dominio}/get/${recurso === 'leituras' ? dominio : recurso}`
      const resposta = page.waitForResponse(r => new URL(r.url()).pathname === path)
      await page.getByLabel('Consultar', { exact: true }).selectOption(recurso)
      const r = await resposta
      expect(r.status()).toBe(200)
      const dados = await r.json()
      if (recurso === 'leituras') leituras = dados
      if (recurso === 'alertas') for (const a of dados) expect(leituras.some(l => l.id === a.leituraId && l.sensorId === a.sensorId)).toBeTruthy()
      await expect(page.locator('#tabela-container')).toBeVisible()
      await expect(page.locator('#linhas tr')).not.toHaveCount(0)
      await expect(page.locator('#instancia')).toContainText(`api-${dominio}-teste`)
      if (recurso === 'leituras') await expect(page.locator('#linhas')).toContainText(dominio === 'qualidade-ar' ? 'µg/m³' : dominio === 'alagamento' ? 'cm' : 'km/h')
    }
  }
  for (const r of urls) { expect(new URL(r.url).origin).toBe(new URL(baseURL).origin); expect(r.metodo).toBe('GET') }
  for (const d of dominios) for (const recurso of ['sensores', d, 'alertas']) expect(urls.some(r => new URL(r.url).pathname === `/${d}/get/${recurso}`)).toBeTruthy()
  await writeFile(new URL('requisicoes-gateway.json', evidencias), JSON.stringify(urls, null, 2))
  await page.getByLabel('Domínio').selectOption('qualidade-ar')
  await page.getByLabel('Consultar', { exact: true }).selectOption('leituras')
  await expect(page.locator('#linhas')).toContainText('PM2.5')
  await page.screenshot({ path: fileURLToPath(new URL('desktop.png', evidencias)), fullPage: true })
})

test('consulta vazia aparece como vazia, com atualização disponível', async ({ page, request }) => {
  await configurar(request, 'alagamento', { cenario: 'vazio' })
  await page.goto('/')
  await expect(page.locator('#estado')).toHaveText('Nenhum sensor cadastrado neste domínio.')
  await expect(page.locator('#quantidade')).toHaveText('0 registros')
  await expect(page.getByRole('button', { name: 'Atualizar dados' })).toBeEnabled()
})

test('falha HTTP não aparece como consulta vazia e permite tentar novamente', async ({ page, request }) => {
  await configurar(request, 'alagamento', { cenario: 'erro' })
  await page.goto('/')
  await expect(page.locator('#estado')).toContainText('HTTP 500')
  await expect(page.locator('#estado')).toHaveClass('estado erro')
  await expect(page.locator('#tabela-container')).toBeHidden()
  await expect(page.locator('#quantidade')).toBeEmpty()
  await configurar(request, 'alagamento', {})
  await page.getByRole('button', { name: 'Atualizar dados' }).click()
  await expect(page.locator('#tabela-container')).toBeVisible()
})

test('JSON inesperado é rejeitado sem mostrar dados vazios', async ({ page, request }) => {
  await configurar(request, 'alagamento', { cenario: 'invalido' })
  await page.goto('/')
  await expect(page.locator('#estado')).toHaveText('A API retornou dados fora do formato esperado.')
  await expect(page.locator('#quantidade')).toBeEmpty()
})

test('falha de rede é informada ao usuário', async ({ page }) => {
  await page.route('**/alagamento/get/sensores', route => route.abort('failed'))
  await page.goto('/')
  await expect(page.locator('#estado')).toContainText('Não foi possível conectar à API')
  await expect(page.getByRole('button', { name: 'Atualizar dados' })).toBeEnabled()
})

test('troca de domínio cancela consulta lenta e não mistura resultados', async ({ page, request }) => {
  await configurar(request, 'alagamento', { atraso: 1200 })
  await page.goto('/')
  await expect(page.locator('#estado')).toHaveText('Carregando dados…')
  await expect(page.getByRole('button', { name: 'Atualizar dados' })).toBeDisabled()
  await page.getByLabel('Domínio').selectOption('qualidade-ar')
  await expect(page.locator('#instancia')).toContainText('api-qualidade-ar-teste')
  await expect(page.getByRole('columnheader', { name: 'Estação' })).toBeVisible()
  // O atraso do primeiro pedido termina depois; ele não pode sobrescrever a seleção atual.
  await page.waitForTimeout(1400)
  await expect(page.locator('#descricao')).toContainText('Qualidade do ar')
  await expect(page.locator('#instancia')).toContainText('api-qualidade-ar-teste')
})

test('timeout libera a atualização e informa o prazo excedido', async ({ page, request }) => {
  await configurar(request, 'alagamento', { atraso: 11000 })
  await page.goto('/')
  await expect(page.locator('#estado')).toContainText('A consulta demorou mais de 10 segundos', { timeout: 14000 })
  await expect(page.getByRole('button', { name: 'Atualizar dados' })).toBeEnabled()
})

test('textos de sensores são mostrados literalmente, sem executar HTML', async ({ page, request }) => {
  await configurar(request, 'alagamento', { cenario: 'texto' })
  await page.goto('/')
  await expect(page.locator('#linhas')).toContainText('<img src=x onerror=alert(1)>')
  await expect(page.locator('#linhas img')).toHaveCount(0)
})

test('histórico grande tem limite visual explícito', async ({ page, request }) => {
  await configurar(request, 'alagamento', { cenario: 'muitos' })
  await page.goto('/')
  await expect(page.locator('#quantidade')).toHaveText('125 registros')
  await expect(page.locator('#linhas tr')).toHaveCount(100)
  await expect(page.locator('#limite')).toContainText('Exibindo 100 de 125 registros')
})

test('tela pequena mantém controles legíveis e rolagem restrita à tabela', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto('/')
  await page.getByLabel('Domínio').selectOption('qualidade-ar')
  await page.getByLabel('Consultar', { exact: true }).selectOption('leituras')
  await expect(page.locator('#linhas')).toContainText('PM2.5')
  await expect(page.getByRole('button', { name: 'Atualizar dados' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy()
  expect(await page.locator('#tabela-container').evaluate(el => el.scrollWidth > el.clientWidth)).toBeTruthy()
  await page.screenshot({ path: fileURLToPath(new URL('mobile.png', evidencias)), fullPage: true })
})

test('gateway preserva os prefixos das APIs e não publica o worker', async ({ request }) => {
  expect((await request.get('/')).status()).toBe(200)
  for (const d of dominios) {
    const r = await request.get(`/${d}/health/ready`)
    expect(r.status()).toBe(200); expect(r.headers()['x-pod']).toBe(`api-${d}-teste`)
  }
  expect((await request.get('/health/ready')).status()).toBe(200)
  expect((await request.get('/alagamentox/get/sensores')).status()).toBe(404)
  expect((await request.get('/interno/alertas/ALAGAMENTO')).status()).toBe(404)
})
