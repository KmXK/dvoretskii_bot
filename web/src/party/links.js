export const titles = { crocodile: 'Крокодил', spy: 'Шпион', mafia: 'Мафия', alias: 'Алиас' }

export function roomTarget(param) {
  const match = /^([a-z]+)_([A-Z2-9]{6})$/.exec(param)
  if (match && Object.hasOwn(titles, match[1])) return '/' + match[1] + '?code=' + match[2]
}

export function normalizeCode(value) {
  return (value || '').toUpperCase().replace(/[^A-Z2-9]/g, '').slice(0, 6)
}

export async function shareInvitation(shareCard, shareLink) {
  try {
    if (await shareCard()) return
  } catch (error) {
    if (error.name === 'AbortError') return
  }
  await shareLink()
}
