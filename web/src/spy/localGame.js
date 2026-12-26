// The local game never sends the roster, deck or ballots to a server.
export const categories = {
  'Город': ['Библиотека', 'Ветеринарная клиника', 'Метро', 'Музей', 'Ночной рынок', 'Пекарня', 'Салон красоты', 'Стадион', 'Стройка', 'Супермаркет', 'Тату-салон', 'Радиостудия'],
  'Путешествия': ['Арктическая станция', 'Аэропорт', 'Вагон-ресторан', 'Горнолыжный курорт', 'Космическая станция', 'Круизный лайнер', 'Летний лагерь', 'Маяк', 'Обсерватория', 'Отель', 'Пляж', 'Тропический остров'],
  'Отдых': ['Аквапарк', 'Ботанический сад', 'Зоопарк', 'Картинг', 'Киностудия', 'Луна-парк', 'Океанариум', 'Оперный театр', 'Планетарий', 'Свадьба', 'Фестиваль музыки', 'Цирк'],
}

function pick(items) {
  return items[Math.floor(Math.random() * items.length)]
}

export function createLocalGame({ names, count, secret, groups, custom }) {
  const places = custom || groups.flatMap(group => categories[group])
  const roster = names.map((name, i) => ({
    name: name.trim() || 'Игрок ' + (i + 1), seat: i + 1, active: true,
  }))
  const seats = roster.map(p => p.seat)
  const pool = [...seats]
  const spies = []
  const size = count || pick(seats)
  while (spies.length < size) {
    const seat = pick(pool)
    spies.push(seat)
    pool.splice(pool.indexOf(seat), 1)
  }
  return {
    phase: 'deal', stage: 1, round: 0, events: [], roster, count, secret, places,
    queue: seats, votes: [], runoff: [], spies, location: pick(places),
  }
}

function discuss(game) {
  const active = game.roster.filter(p => p.active)
  return {
    ...game, phase: 'talk', round: game.round + 1, stage: game.stage + 1,
    queue: [], votes: [], runoff: [], speaker: pick(active).seat,
  }
}

function voters(game) {
  const final = game.roster.filter(p => p.active).length === 2
  return game.roster.filter(p => final ? !p.active : p.active).map(p => p.seat)
}

function startVote(game, runoff = []) {
  return {
    ...game, phase: 'vote', stage: game.stage + 1, votes: [], runoff,
    queue: game.secret ? voters(game) : [],
  }
}

function exclude(game, target, reason) {
  const player = game.roster.find(p => p.seat === target)
  const roster = game.roster.map(p => p === player ? { ...p, active: false } : p)
  const active = roster.filter(p => p.active)
  const events = [...game.events, reason + ' · №' + target + ' ' + player.name]
  const next = { ...game, events, roster, votes: [], queue: [], runoff: [] }
  const spy = active.some(p => game.spies.includes(p.seat))
  if (spy && active.length > 1) return discuss(next)
  return {
    ...next, phase: 'end', stage: game.stage + 1, winner: spy ? 'spies' : 'locals',
    summary: spy ? 'Шпион остался за столом один.' : 'В игре не осталось шпионов.',
  }
}

export function localAction(game, action, { seat, target } = {}) {
  const [turn, ...queue] = game.queue
  if (game.phase === 'deal' && action === 'ready' && seat === turn) {
    return queue.length ? { ...game, queue } : discuss(game)
  }
  if (game.phase === 'talk' && action === 'begin') return startVote(game)
  if (game.phase !== 'vote') return game
  if (!game.secret && action === 'tie') {
    const finalists = game.roster.filter(p => p.active).map(p => p.seat)
    if (finalists.length !== 2) return game
    if (!game.runoff.length) return startVote(game, finalists)
    return exclude(game, pick(finalists), 'Жребий')
  }
  if (action !== 'vote') return game
  if (!game.roster.some(p => p.seat === target && p.active)) return game
  if (!game.secret) return exclude(game, target, 'Совет ' + game.round)
  if (seat !== turn || target === turn || (game.runoff.length && !game.runoff.includes(target))) return game

  const votes = [...game.votes, target]
  if (queue.length) return { ...game, votes, queue }
  const totals = new Map()
  for (const id of votes) totals.set(id, (totals.get(id) || 0) + 1)
  const top = Math.max(...totals.values())
  const tied = [...totals.keys()].filter(id => totals.get(id) === top)
  if (tied.length > 1 && !game.runoff.length) return startVote(game, tied)
  const reason = tied.length > 1 ? 'Жребий' : 'Совет ' + game.round + ' · голосов ' + top
  return exclude(game, pick(tied), reason)
}

// Only the current handoff gets a card. Never pass previous votes into the UI.
export function localView(game) {
  const { phase, stage, round, events, count, runoff, speaker, winner, summary, secret } = game
  const turn = game.queue[0]
  const spy = phase === 'deal' ? game.spies.includes(turn) : null
  const eligible = voters(game)
  const roster = game.roster.map(p => ({
    ...p, ready: phase === 'vote' && secret && eligible.includes(p.seat) && !game.queue.includes(p.seat),
    spy: phase === 'end' ? game.spies.includes(p.seat) : null,
  }))
  return {
    places: game.places,
    room: {
      local: true, phase, stage, round, events, count, runoff, speaker, winner, summary, secret,
      turn, roster, spy, seats: roster.map(p => p.seat), voters: eligible,
      location: phase === 'end' || spy === false ? game.location : null,
    },
  }
}
