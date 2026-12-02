import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

export default defineConfig({
  testDir: '.',
  testMatch: '*.spec.mjs',
  fullyParallel: false,
  workers: 1,
  timeout: 25000,
  reporter: 'list',
  outputDir: fileURLToPath(new URL('../../output/cliente-playwright/', import.meta.url)),
  use: {
    baseURL: process.env.CLIENTE_TEST_URL ?? 'http://127.0.0.1:39085',
    browserName: 'chromium',
    // Chrome usa perfil temporário de automação; não lê o perfil pessoal.
    ...(process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ? { launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE } } : { channel: 'chrome' }),
    headless: true,
    viewport: { width: 1366, height: 900 },
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure'
  }
})
