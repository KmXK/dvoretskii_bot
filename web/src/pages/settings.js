export function matchesFeature(item, search, filter) {
  const query = search.trim().replace(/^\//, '').toLowerCase().replaceAll('ё', 'е')
  const labels = Object.values(item.options).map(o => o.label)
  const fields = [item.title, item.command, item.description, item.key, ...item.aliases, ...labels]
  return fields.join(' ').toLowerCase().replaceAll('ё', 'е').includes(query)
    && (filter === 'all' || (filter === 'options' ? labels.length > 0 : item.active === (filter === 'on')))
}
