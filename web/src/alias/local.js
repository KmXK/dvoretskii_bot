// The shared phone keeps its own clock and deck, including while disconnected.
export function singlePhone(selected, name, recent = []) {
  return {
    local: true, me: 1, host: 1, control: true, phase: 'lobby', stage: 0,
    teams: 2, names: ['Искры', 'Кометы', 'Молнии', 'Призраки'],
    selected, recent, game: 0, goal: 0, offers: {}, serial: 4,
    players: Array.from({ length: 4 }, (_, i) => ({
      id: i + 1, name: i === 0 && name ? name : 'Игрок ' + (i + 1), team: i % 2, device: 1,
    })),
  }
}

function shuffle(items) {
  for (let i = items.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1))
    ;[items[i], items[j]] = [items[j], items[i]]
  }
  return items
}

function shuffledTeams(players, count) {
  const order = shuffle(Array.from({ length: count }, (_, i) => i))
  const people = shuffle([...players])
  const targets = people.map((_, i) => order[i % count])
  const pairs = new Set(people.map((p, i) => p.team + ':' + targets[i]))
  if (people.length > count && pairs.size === count && new Set(people.map(p => p.team)).size === count) {
    ;[targets[0], targets[1]] = [targets[1], targets[0]]
  }
  return people.map((p, i) => ({ ...p, team: targets[i] }))
}

const wordKey = word => word.toLowerCase().replaceAll('ё', 'е')

function cards(selected, packs) {
  const unique = new Map()
  for (const source of selected) {
    for (const word of packs[source].words) {
      const key = wordKey(word)
      if (!unique.has(key)) unique.set(key, { word, source })
    }
  }
  return [...unique.values()]
}

function refill(words, recent) {
  const age = new Map(recent.map((key, i) => [key, i]))
  const fresh = [], used = []
  words.forEach(({ word }, i) => (age.has(wordKey(word)) ? used : fresh).push(i))
  shuffle(fresh)
  used.sort((a, b) => age.get(wordKey(words[a].word)) - age.get(wordKey(words[b].word)))
  const batch = Math.max(2, Math.floor(used.length / 4))
  for (let i = 0; i < used.length; i += batch) fresh.push(...shuffle(used.slice(i, i + batch)))
  return fresh.reverse()
}

function draw(r) {
  r.deck = r.deck.length ? [...r.deck] : refill(r.words, r.recent)
  const { word, source } = r.words[r.deck.pop()]
  r.word = word
  r.source = source
  const key = wordKey(word)
  r.recent = [...r.recent.filter(w => w !== key), key].slice(-16000)
}

function start(r, packs) {
  // A restored lobby can reference a private pack deleted on another device.
  if (r.phase === 'lobby') r.selected = r.selected.filter(id => packs[id]?.words?.length)
  const groups = Array.from({ length: r.teams }, (_, t) => r.players.filter(p => p.team === t))
  if (!r.selected.length || groups.some(g => g.length < 2)) return
  const offset = r.game % r.teams
  const order = [...groups.slice(offset), ...groups.slice(0, offset)]
  r.queue = Array.from({ length: Math.max(...groups.map(g => g.length)) },
    (_, i) => order.map(g => g[(i + Math.floor(r.game / r.teams)) % g.length].id)).flat()
  r.game++
  r.scores = (r.teams === 1 ? r.players : groups).map(() => 0)
  r.turn = r.hits = r.skips = 0
  r.result = r.word = null
  if (r.phase === 'lobby') r.words = cards(r.selected, packs)
  r.phase = 'ready'
  r.deck = []
}

function scoreIndex(r) {
  const index = r.players.findIndex(p => p.id === r.queue[r.turn])
  return r.teams === 1 ? index : r.players[index].team
}

function finishTurn(r, played, team) {
  const index = scoreIndex(r)
  r.hits = played.filter(card => card.hit).length
  r.skips = played.length - r.hits
  const delta = r.scores.map(() => 0)
  delta[index] = r.teams === 1 ? r.hits : r.hits - r.skips
  if (team >= 0) delta[r.teams === 1 ? index : team]++
  r.scores = r.beforeTurn.map((score, i) => score + delta[i])
  r.result = { word: r.word, team, cards: played, delta, hits: r.hits, skips: r.skips }
  const best = Math.max(...r.scores)
  const finished = r.goal
    ? (r.turn + 1) % r.scores.length === 0 && best >= r.goal && r.scores.filter(n => n === best).length === 1
    : r.turn + 1 === r.queue.length
  r.phase = finished ? 'end' : 'summary'
}

export function localAction(room, action, body, packs, now) {
  if (action === 'leave') return null
  const r = { ...room, stage: room.stage + 1 }
  if (action === 'reset') {
    return { ...r, phase: 'lobby', result: null, queue: [], scores: [], deck: [], words: [], played: [], word: null }
  }
  const { id, name, team } = body
  if (r.phase === 'lobby') {
    if (action === 'team_name') {
      const title = name.trim().replace(/\s+/g, ' ')
      const other = r.names.findIndex(n => n.toLowerCase() === title.toLowerCase())
      if (!title || title.length > 24 || (other >= 0 && other < r.teams && other !== team)) return room
      r.names = [...r.names]
      if (other >= r.teams) r.names[other] = r.names[team]
      r.names[team] = title
    }
    if (action === 'teams') {
      r.teams = body.count
      r.players = r.players.map((p, i) => ({ ...p, team: i % r.teams }))
    }
    if (action === 'rename' || action === 'move') {
      r.players = r.players.map(p => p.id !== id ? p : { ...p, ...(action === 'move' ? { team } : { name }) })
    }
    if (action === 'remove') r.players = r.players.filter(p => p.id !== id)
    if (action === 'add') {
      const sizes = Array.from({ length: r.teams }, (_, t) => r.players.filter(p => p.team === t).length)
      r.players = [...r.players, { id: ++r.serial, name, team: sizes.indexOf(Math.min(...sizes)), device: 1 }]
    }
    if (action === 'goal') r.goal = body.goal
    if (action === 'pick') r.selected = body.selected
    if (action === 'shuffle') r.players = shuffledTeams(r.players, r.teams)
    if (action === 'start') start(r, packs)
  } else if (r.phase === 'end' && action === 'rematch') {
    start(r, packs)
  } else if (r.phase === 'ready' && action === 'begin') {
    r.phase = 'play'
    r.beforeTurn = r.scores
    r.played = []
    r.deadline = now + 60000
    draw(r)
  } else if (r.phase === 'play') {
    if (now >= r.deadline) r.phase = 'last'
    else if (action === 'hit' || action === 'skip') {
      r.played = [...r.played, { word: r.word, hit: action === 'hit' }]
      r.scores = [...r.scores]
      r.scores[scoreIndex(r)] += action === 'hit' ? 1 : r.teams === 1 ? 0 : -1
      if (action === 'hit') r.hits++
      else r.skips++
      draw(r)
    }
  } else if (r.phase === 'last' && action === 'award') {
    finishTurn(r, r.played, team)
    r.played = []
  } else if (r.phase === 'summary' || r.phase === 'end') {
    const { cards, team: awarded } = r.result
    if (action === 'correct') {
      const { index, hit } = body
      if (!Number.isInteger(index) || !cards[index] || typeof hit !== 'boolean') return room
      finishTurn(r, cards.map((card, i) => i === index ? { ...card, hit } : card), awarded)
    } else if (action === 'correct_last') {
      if (!Number.isInteger(team) || team < -1 || team >= r.teams) return room
      finishTurn(r, cards, team)
    } else if (r.phase === 'summary' && action === 'next') {
      r.turn = (r.turn + 1) % r.queue.length
      r.hits = r.skips = 0
      r.result = null
      r.phase = 'ready'
    }
  }
  return r
}
