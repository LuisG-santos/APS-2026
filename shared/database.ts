const SERVICOS = { alagamento: 'aps_alagamento', qualidade_ar: 'aps_qualidade_ar', transito: 'aps_transito', alertas: 'aps_alertas' } as const
export function validarUrlRuntime(url: string | undefined, schema: keyof typeof SERVICOS) {
  if (!url) throw new Error('Configure DATABASE_URL do servico')
  let parsed: URL
  try { parsed = new URL(url) } catch { throw new Error('DATABASE_URL invalida') }
  if (!['postgres:', 'postgresql:'].includes(parsed.protocol) || parsed.searchParams.get('schema') !== schema ||
      decodeURIComponent(parsed.username) !== SERVICOS[schema]) throw new Error('DATABASE_URL nao pertence ao usuario/schema do servico')
  return url
}
