import { decks } from './cards.js'

export { decks }
export const familyThemes = Object.keys(decks).filter(t => t !== '18+')
export const maxLevelSize = 2500

// Deal any remainder to the easier levels. The model returns cards in difficulty order.
export function splitGenerated(cards) {
  const edge = n => Math.ceil(cards.length * n / 3)
  return [0, 1, 2].map(i => cards.slice(edge(i), edge(i + 1)).join('|'))
}

export const challenges = ['Одной рукой', 'В замедленной съёмке', 'Сидя', 'Как робот', 'С закрытыми глазами', 'Как в немом кино']
export const defaults = { seconds: 60, level: 'risk', goal: 10, last: true, theatre: false, penalty: true }

export function buildDeck(selected, custom) {
  const seen = new Set()
  return [0, 1, 2].map(i => selected.flatMap(title =>
    (title === 'Свои' ? custom : decks[title])[i].split('|')
  ).map(w => w.trim().replace(/\s+/g, ' ')).filter(word => {
    const key = word.toLowerCase().replaceAll('ё', 'е')
    if (!word || seen.has(key)) return false
    seen.add(key)
    return true
  }))
}
