// The single-phone table lives only in this page. Never send its players or PIN to the API.
export function localRoom(roles) {
  return {
    local: true, host: true, code: 'local', round: 1, dealt: false, limit: 24, auto: true,
    members: [{ name: 'Ведущий', me: true, host: true }],
    cards: roles.map(({ name, art }) => ({ name, art, count: 0 })),
    images: {}, notes: '',
  }
}

function shuffled(values) {
  const result = values.slice()
  const random = new Uint32Array(1)
  for (let n = result.length; n > 1; n--) {
    const bound = Math.floor(2 ** 32 / n) * n
    do { crypto.getRandomValues(random) } while (random[0] >= bound)
    const i = random[0] % n
    const last = result[n - 1]
    result[n - 1] = result[i]
    result[i] = last
  }
  return result
}

function deal(room) {
  const pool = shuffled(room.cards.flatMap(c => Array(c.count).fill(c)))
  if (!pool.length || pool.length !== room.members.length - 1) {
    throw new Error('Нужна одна карта на каждого игрока.')
  }
  const portraits = new Map()
  return pool.map(({ name, art, image }, i) => {
    if (!portraits.get(art)?.length) portraits.set(art, shuffled(art == null ? [1, 2] : [0, 1, 2]))
    const card = { name, art, image: image || room.images[name], variant: portraits.get(art).pop() }
    return { seat: i + 1, name: room.members[i + 1].name, guest: true, card }
  })
}

function uniqueName(value, items) {
  const name = value.trim()
  if (!name || name.length > 32 || items.some(item => item.name.toLowerCase() === name.toLowerCase())) {
    throw new Error('Выберите другое имя.')
  }
  return name
}

function pass(queue, pin) {
  if (typeof pin !== 'string' || !/^[0-9]{4}$/.test(pin)) throw new Error('Введите четыре цифры.')
  return { queue, pin, index: 0 }
}

export function localView(room) {
  if (room.passing) {
    const { index, queue } = room.passing
    return {
      local: true, code: room.code, round: room.round, host: true, dealt: true,
      passing: { index, total: queue.length, current: queue[index] },
    }
  }
  return {
    ...room, roles: room.cards.map(c => c.name),
    cards: room.cards.map(c => ({ ...c, image: c.image || room.images[c.name] })),
  }
}

export function updateLocal(room, action, fields = {}) {
  const { name, count, pin } = fields
  if (action === 'close') return null
  if (action === 'finish' && room.dealt && (!room.passing || room.passing.index === room.passing.queue.length)) {
    const next = { ...room, dealt: false, notes: '', round: room.round + 1 }
    delete next.passing
    delete next.players
    return next
  }
  if (room.passing) {
    const { passing } = room
    if (action === 'next' && passing.index < passing.queue.length) {
      return { ...room, passing: { ...passing, index: passing.index + 1 } }
    }
    if (action !== 'unlock' || pin !== passing.pin) throw new Error('Неверный PIN-код.')
    return { ...room, passing: null }
  }
  if (room.dealt) {
    if (action === 'notes') return { ...room, notes: fields.notes.trim() }
    if (action === 'show') {
      const player = room.players.find(p => p.seat === fields.seat)
      if (player) return { ...room, passing: pass([player], pin) }
    }
    throw new Error('Карты уже разданы.')
  }

  const next = { ...room, cards: room.cards.map(c => ({ ...c })) }
  switch (action) {
    case 'swap_host': {
      const current = room.members[0]
      const player = room.members.find(m => m.guest && m.name === name)
      if (!player) throw new Error('Выберите нового ведущего.')
      const former = current.named ? current.name : uniqueName(fields.former, room.members)
      next.members = room.members.map(m => {
        if (m === current) return { ...m, name, named: true }
        return m === player ? { ...m, name: former } : m
      })
      break
    }
    case 'guest':
      if (room.members.length > room.limit) throw new Error('Все места заняты.')
      next.members = [...room.members, { name: uniqueName(name, room.members), guest: true }]
      break
    case 'remove_guest':
      next.members = room.members.filter(m => !m.guest || m.name !== name)
      break
    case 'count': {
      const card = next.cards.find(c => c.name === name)
      if (!Number.isInteger(count) || count < 0 || count > room.limit) throw new Error('Проверьте количество карт.')
      card.count = count
      if (card.art === 1) next.auto = false
      break
    }
    case 'auto':
      next.auto = true
      break
    case 'add':
      if (next.cards.filter(c => c.art == null).length >= room.limit) throw new Error('Достигнут лимит своих ролей.')
      next.cards.push({
        name: uniqueName(name, next.cards), art: null, text: fields.text, count: 1,
        image: fields.image ? 'data:image/jpeg;base64,' + fields.image : null,
      })
      break
    case 'remove':
      next.cards = next.cards.filter(c => c.art != null || c.name !== name)
      break
    case 'images':
      next.images = fields.images
      break
    case 'deal': {
      const players = deal(room)
      return { ...room, dealt: true, players, passing: pass(players, pin) }
    }
    default:
      throw new Error('Действие недоступно.')
  }
  if (next.auto) {
    const special = next.cards.reduce((sum, c) => sum + (c.art === 1 ? 0 : c.count), 0)
    next.cards.find(c => c.art === 1).count = Math.max(0, next.members.length - 1 - special)
  }
  return next
}
