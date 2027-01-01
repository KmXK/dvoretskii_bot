import { singlePhone, localAction } from '../alias/local.js'
import { challenges } from './decks.js'

export function phone(name) {
  return { ...singlePhone([], name), mode: 'teams',
    names: ['Мимы', 'Иллюзионисты', 'Акробаты', 'Жонглёры', 'Фокусники', 'Клоуны'] }
}

export function actorIndex(r) {
  const i = r.players.findIndex(p => p.id === r.queue[r.turn])
  return r.mode === 'coop' ? 0 : r.mode === 'solo' ? i : r.players[i].team
}

const random = n => Math.floor(Math.random() * n)

function draw(r) {
  const { level, theatre } = r.options
  r.challenge = theatre ? random(challenges.length) : null
  r.word = null
  r.bags = r.bags.map((bag, i) => bag.length ? bag : [...r.deck[i]])
  if (level === 'risk') {
    r.choices = r.bags.map(bag => bag[random(bag.length)])
  } else {
    const i = level === 'mixed' ? random(3) : ['easy', 'medium', 'hard'].indexOf(level)
    select(r, i, r.bags[i][random(r.bags[i].length)])
  }
}

function select(r, i, word) {
  r.word = word
  r.points = r.options.level === 'risk' ? i + 1 : 1
  r.choices = []
  r.bags[i] = r.bags[i].filter(w => w !== word)
}

function tally(r, finish) {
  const index = actorIndex(r)
  r.scores = [...r.before]
  for (const card of r.cards) {
    if (card.target < 0) r.scores[index] -= card.cost
    else {
      r.scores[card.target] += card.points
      if (r.mode === 'solo') r.scores[index] += card.points
    }
  }
  if (!finish) return
  const best = Math.max(...r.scores)
  const over = !r.options.goal || r.mode === 'coop' ? r.turn + 1 === r.queue.length :
    (r.turn + 1) % r.scores.length === 0 && best >= r.options.goal && r.scores.filter(n => n === best).length === 1
  r.phase = over ? 'end' : 'summary'
  r.result = { cards: r.cards }
}

export function play(room, action, body = {}, now = Date.now()) {
  if (action === 'leave') return null
  const r = { ...room, stage: room.stage + 1 }
  if (action === 'reset') return { ...r, phase: 'lobby', result: null }
  if (action === 'format') return localAction({ ...room, mode: body.mode }, 'teams', body)
  if (action === 'start' || action === 'rematch') {
    const groups = Array.from({ length: r.teams }, (_, i) => r.players.filter(p => p.team === i))
    if (groups.some(g => g.length < 2)) return room
    const order = groups.slice(r.game % r.teams).concat(groups.slice(0, r.game % r.teams))
    r.queue = Array.from({ length: Math.max(...groups.map(g => g.length)) },
      (_, i) => order.map(g => g[(i + Math.floor(r.game / r.teams)) % g.length].id)).flat()
    r.game++
    r.deck = body.deck || r.deck
    const options = body.options || r.options
    r.options = r.mode === 'solo' ? { ...options, penalty: true } : options
    r.bags = [[], [], []]
    r.scores = (r.mode === 'solo' ? r.players : groups).map(() => 0)
    r.turn = 0
    r.phase = 'ready'
    r.result = null
  } else if (r.phase === 'lobby') return localAction(room, action, body)
  else if (r.phase === 'ready' && action === 'begin') {
    r.phase = 'play'
    r.deadline = now + r.options.seconds * 1000
    r.cards = []
    r.before = r.scores
    draw(r)
  } else if (r.phase === 'play' && now >= r.deadline) {
    if (r.word && r.options.last) r.phase = 'last'
    else tally(r, true)
  } else if (r.phase === 'play' && action === 'choose' && r.choices[body.index]) {
    r.bags = [...r.bags]
    select(r, body.index, r.choices[body.index])
  } else if (['play', 'last'].includes(r.phase) && action === 'mark' && r.word) {
    const last = r.phase === 'last'
    const cost = !last && r.options.penalty ? (r.options.level === 'risk' ? 2 : 1) : 0
    r.cards = [...r.cards, { word: r.word, target: body.target, last, cost, points: r.points + Number(r.options.theatre) }]
    tally(r, last)
    if (!last) draw(r)
  } else if (r.result && action === 'revise') {
    r.cards = r.cards.map((c, i) => i === body.index ? { ...c, target: body.target } : c)
    tally(r, true)
  } else if (r.phase === 'summary' && action === 'next') {
    r.turn = (r.turn + 1) % r.queue.length
    r.phase = 'ready'
    r.result = null
  }
  return r
}
