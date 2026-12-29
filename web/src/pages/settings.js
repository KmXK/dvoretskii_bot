export function matchesFeature(item, search, filter, includeGuide = false) {
  const query = search.trim().replace(/^\//, '').toLowerCase().replaceAll('ё', 'е')
  const labels = Object.values(item.options).map(o => o.label)
  const fields = [item.title, item.command, item.description, item.key, ...item.aliases, ...labels]
  if (includeGuide) fields.push(...(item.guide || []))
  return fields.join(' ').toLowerCase().replaceAll('ё', 'е').includes(query)
    && (filter === 'all' || (filter === 'options' ? labels.length > 0 : item.active === (filter === 'on')))
}

export function settingsTarget(param) {
  if (param === 'preferences') return '/settings?personal=1'
  const match = /^settings_(-?[1-9]\d*)$/.exec(param)
  return match && Number.isSafeInteger(Number(match[1])) ? '/settings/' + match[1] : null
}

// Telegram repeats the title at the start of every help page.
export function guideLines(pages) {
  return pages.flatMap(page => page.split('\n').slice(1)).filter(line => line.trim())
}

export function helpItems(data) {
  const { keys, commands, games } = data.help
  return [
    ...commands,
    ...data.features.filter(item => keys.includes(item.key)),
    ...Object.entries(games).map(([key, title]) => ({
      key, title, section: 'games', active: true, options: {}, aliases: [],
      path: key === 'alias_game' ? '/alias' : '/' + key,
    })),
  ]
}
