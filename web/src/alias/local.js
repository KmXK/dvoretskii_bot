// The shared phone keeps its own clock and deck, including while disconnected.
export function singlePhone(pack, name) {
  return {
    local: true, me: 1, host: 1, control: true, phase: 'lobby', stage: 0,
    teams: 2, pack, offers: {}, serial: 4,
    players: Array.from({ length: 4 }, (_, i) => ({
      id: i + 1, name: i === 0 && name ? name : 'Игрок ' + (i + 1), team: i % 2, device: 1,
    })),
  }
}

function draw(r) {
  r.deck = [...r.deck]
  if (!r.deck.length) {
    r.deck = [...r.words]
    for (let i = r.deck.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1))
      ;[r.deck[i], r.deck[j]] = [r.deck[j], r.deck[i]]
    }
    if (r.deck.at(-1) === r.word) r.deck.unshift(r.deck.pop())
  }
  r.word = r.deck.pop()
}

export function localAction(room, action, body, packs, now) {
  if (action === 'leave') return null
  const r = { ...room, stage: room.stage + 1 }
  if (action === 'reset') {
    return { ...singlePhone(r.pack), players: r.players, teams: r.teams, serial: r.serial, stage: r.stage }
  }
  const { id, name, team } = body
  if (r.phase === 'lobby') {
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
    if (action === 'pick') r.pack = id
    if (action === 'start') {
      const groups = Array.from({ length: r.teams }, (_, t) => r.players.filter(p => p.team === t))
      if (groups.some(g => g.length < 2)) return room
      r.queue = Array.from({ length: Math.max(...groups.map(g => g.length)) },
        (_, i) => groups.map(g => g[i % g.length].id)).flat()
      r.scores = groups.map(() => 0)
      r.turn = r.hits = r.skips = 0
      r.phase = 'ready'
      r.words = packs[r.pack].words
      r.deck = []
    }
  } else if (r.phase === 'ready' && action === 'begin') {
    r.phase = 'play'
    r.deadline = now + 60000
    draw(r)
  } else if (r.phase === 'play') {
    if (now >= r.deadline) r.phase = 'last'
    else if (action === 'hit' || action === 'skip') {
      if (action === 'hit') {
        const speaker = r.players.find(p => p.id === r.queue[r.turn])
        r.scores = [...r.scores]
        r.scores[speaker.team]++
        r.hits++
      } else r.skips++
      draw(r)
    }
  } else if (r.phase === 'last' && action === 'award') {
    r.scores = [...r.scores]
    if (team >= 0) r.scores[team]++
    r.result = { word: r.word, team, hits: r.hits, skips: r.skips }
    r.phase = r.turn + 1 === r.queue.length ? 'end' : 'summary'
  } else if (r.phase === 'summary' && action === 'next') {
    r.turn++
    r.hits = r.skips = 0
    r.result = null
    r.phase = 'ready'
  }
  return r
}
