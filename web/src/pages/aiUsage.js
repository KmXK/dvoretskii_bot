export function timeline({ start, step, end, series }) {
  const values = new Map(series.map(row => [row.name, row]))
  const format = new Intl.DateTimeFormat('ru', {
    timeZone: 'Europe/Minsk',
    ...(step === 3600 ? { hour: '2-digit', minute: '2-digit' } : { day: '2-digit', month: '2-digit' }),
  })
  return Array.from({ length: Math.floor((end - start) / step) + 1 }, (_, index) => {
    const row = values.get(index)
    return {
      label: format.format((start + index * step) * 1000),
      cost: row ? row.cost : 0, tokens: row?.tokens ?? 0, calls: row?.calls ?? 0,
      cached: row?.cached ?? 0, errors: row?.errors ?? 0,
    }
  })
}

export const percent = (n, d) => d ? (100 * n / d).toLocaleString('ru', { maximumFractionDigits: 1 }) + '%' : '—'
export const money = n => n == null ? '—' : n.toLocaleString('ru', {
  style: 'currency', currency: 'USD', maximumFractionDigits: Math.abs(n) < .01 ? 6 : 4,
})
