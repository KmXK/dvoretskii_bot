const fmt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
export function distance(meters) {
  return meters < 1000 ? meters + ' м' : fmt.format(meters / 1000) + ' км'
}
