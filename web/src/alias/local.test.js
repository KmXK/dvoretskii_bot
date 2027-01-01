import test from 'node:test'
import assert from 'node:assert/strict'
import { singlePhone, localAction } from './local.js'

const packs = { test: { words: ['кран', 'йод', 'нос', 'санки', 'пешка'] } }

test('a shared phone handles the whole game without fetching any new cards', () => {
  let r = singlePhone(['test'], 'Лена')
  let now = 0
  function act(action, data = {}) {
    r = localAction(r, action, data, packs, now)
  }
  act('add', { name: 'Пётр' })
  act('rename', { id: 2, name: 'Ира' })
  act('move', { id: 5, team: 1 })
  act('start')
  assert.deepEqual(r.queue, [1, 2, 3, 4, 1, 5])
  for (let i = 0; i < 6; i++) {
    assert.equal(r.phase, 'ready')
    act('begin')
    const seen = new Set([r.word])
    for (let j = 0; j < 4; j++) {
      const before = r.word
      act(j === 0 ? 'hit' : 'skip')
      assert.notEqual(r.word, before)
      seen.add(r.word)
    }
    assert.equal(seen.size, 5)
    now += 60000
    const word = r.word
    act('hit')
    assert.equal(r.phase, 'last')
    assert.equal(r.word, word)
    assert.equal(r.hits, 1)
    act('award', { team: i ? -1 : 1 })
    assert.equal(r.result.word, word)
    if (i < 5) act('next')
  }
  assert.equal(r.phase, 'end')
  assert.deepEqual(r.scores, [-6, -5])
  act('reset')
  assert.equal(r.phase, 'lobby')
  assert.equal(r.players[1].name, 'Ира')
  act('leave')
  assert.equal(r, null)
})

test('shared devices cannot start with a single player on a team', () => {
  let r = singlePhone(['test'])
  r = localAction(r, 'teams', { count: 3 })
  assert.equal(localAction(r, 'start', {}, packs, 0).phase, 'lobby')
})

test('team names are unique and survive team changes and a rematch', () => {
  let r = singlePhone(['test'])
  r = localAction(r, 'team_name', { team: 0, name: '  Чайные  совы ' })
  r = localAction(r, 'team_name', { team: 1, name: 'чайные СОВЫ' })
  assert.deepEqual(r.names.slice(0, 2), ['Чайные совы', 'Кометы'])
  r = localAction(r, 'team_name', { team: 1, name: 'Молнии' })
  r = localAction(r, 'teams', { count: 3 })
  assert.deepEqual(r.names.slice(0, 3), ['Чайные совы', 'Молнии', 'Кометы'])
  r = localAction(r, 'teams', { count: 2 })
  r = localAction(r, 'start', {}, packs, 0)
  r = localAction(r, 'reset', {})
  assert.deepEqual(r.names.slice(0, 2), ['Чайные совы', 'Молнии'])
})

test('mixed packs deduplicate words and keep recent cards out of rematches', () => {
  const decks = {
    a: { words: ['Ёж', 'Сова', 'Слон', 'Сом', 'Пёс'] },
    b: { words: ['ЕЖ', 'сова', 'Крот', 'Кит', 'Кот'] },
  }
  let r = singlePhone(['a'])
  const act = (action, data = {}, now = 0) => { r = localAction(r, action, data, decks, now) }
  act('pick', { selected: ['a', 'b'] })
  act('start')
  assert.equal(r.words.length, 8)
  const words = []
  for (let i = 0; i < 3; i++) {
    if (i) act('rematch')
    assert.equal(r.game, i + 1)
    assert.deepEqual(r.scores, [0, 0])
    for (let j = 0; j < 4; j++) {
      act('begin')
      words.push(r.word)
      act('tick', {}, 60000)
      act('award', { team: 0 })
      if (j < 3) act('next')
    }
    assert.equal(r.phase, 'end')
  }
  assert.equal(new Set(words.slice(0, 8)).size, 8)
  assert.equal(new Set(words.slice(4, 12)).size, 8)
  act('reset')
  assert.deepEqual(r.selected, ['a', 'b'])
  assert.equal(r.recent.length, 8)
})

test('shuffling changes teammates without losing players or team names', () => {
  let r = singlePhone(['test'])
  const firstPair = state => state.players.filter(p => p.team === state.players[0].team).map(p => p.id).sort()
  for (let i = 0; i < 20; i++) {
    const pair = firstPair(r)
    r = localAction(r, 'shuffle', {})
    assert.equal(firstPair(r).length, 2)
    assert.ok(pair.some(id => firstPair(r).includes(id)))
    assert.notDeepEqual(firstPair(r), pair)
    assert.deepEqual(r.players.map(p => p.id).sort(), [1, 2, 3, 4])
  }
})

test('target score waits for equal turns and a single winner, including after a full lap', () => {
  let r = singlePhone(['test'])
  const act = (action, data = {}, now = 0) => { r = localAction(r, action, data, packs, now) }
  act('goal', { goal: 1 })
  act('start')
  for (const [step, team] of [0, 1, -1, -1, 1, -1].entries()) {
    act('begin')
    if (!step) {
      act('skip')
      assert.deepEqual(r.scores, [-1, 0])
      act('hit')
    }
    act('tick', {}, 60000)
    act('award', { team })
    if (step < 5) {
      assert.equal(r.phase, 'summary')
      act('next')
    }
  }
  assert.equal(r.phase, 'end')
  assert.deepEqual(r.scores, [1, 2])
})

test('reviewing a turn preserves previous points and recalculates the winner and last word', () => {
  let r = singlePhone(['test'])
  const act = (action, data = {}, now = 0) => { r = localAction(r, action, data, packs, now) }
  act('goal', { goal: 1 })
  act('start')
  act('begin')
  act('tick', {}, 60000)
  act('award', { team: 0 })
  assert.deepEqual(r.result.cards, [])
  act('next')
  assert.equal(r.result, null)
  act('begin')
  const first = r.word
  act('hit')
  const second = r.word
  act('skip')
  const last = r.word
  act('tick', {}, 60000)
  act('award', { team: 1 })
  assert.equal(r.phase, 'summary')
  const original = r
  act('correct', { index: 1, hit: true })
  assert.deepEqual(original.result.cards, [{ word: first, hit: true }, { word: second, hit: false }])
  assert.deepEqual(original.scores, [1, 1])
  assert.equal(r.phase, 'end')
  assert.deepEqual(r.scores, [1, 3])
  assert.deepEqual(r.result.delta, [0, 3])
  assert.equal(r.result.hits, 2)
  assert.equal(r.result.skips, 0)
  act('correct_last', { team: 0 })
  assert.equal(r.phase, 'summary')
  assert.deepEqual(r.scores, [2, 2])
  act('correct_last', { team: -1 })
  assert.deepEqual(r.scores, [1, 2])
  act('correct', { index: 1, hit: false })
  assert.equal(r.phase, 'end')
  assert.deepEqual(r.scores, [1, 0])
  assert.equal(r.word, last)
  assert.equal(r.recent, original.recent)
  assert.equal(r.deck, original.deck)
  act('rematch')
  assert.equal(r.result, null)
  assert.deepEqual(r.scores, [0, 0])
})

test('restored lobbies skip removed packs and never start with an empty deck', () => {
  const saved = singlePhone(['removed', 'test'])
  const started = localAction(saved, 'start', {}, packs, 0)
  assert.deepEqual(started.selected, ['test'])
  assert.deepEqual(saved.selected, ['removed', 'test'])
  const playing = localAction(started, 'begin', {}, packs, 1)
  assert.ok(packs.test.words.includes(playing.word))
  const empty = localAction(saved, 'start', {}, {}, 0)
  assert.equal(empty.phase, 'lobby')
  assert.deepEqual(empty.selected, [])
})

test('everyone explains in turn for individual scores', () => {
  let room = singlePhone(['test'], 'Лена')
  room = localAction(room, 'teams', { count: 1 }, packs, 0)
  room = localAction(room, 'start', {}, packs, 0)
  assert.deepEqual(room.queue, [1, 2, 3, 4])
  assert.deepEqual(room.scores, [0, 0, 0, 0])
})

test('personal goal waits for equal turns and credits only the speaker', () => {
  let r = singlePhone(['test'], 'Лена')
  let now = 0
  function act(action, data = {}) {
    r = localAction(r, action, data, packs, now)
  }
  act('teams', { count: 1 })
  act('goal', { goal: 1 })
  act('start')
  for (let i = 0; i < 4; i++) {
    if (i) act('next')
    act('begin')
    act('skip')
    assert.equal(r.scores[i], -1)
    if (i === 1) act('hit')
    now += 61000
    act('tick')
    act('award', { team: 0 })
    assert.equal(r.phase, i < 3 ? 'summary' : 'end')
  }
  assert.deepEqual(r.scores, [0, 1, 0, 0])
  act('correct', { index: 0, hit: true })
  assert.equal(r.phase, 'end')
  act('correct_last', { team: -1 })
  assert.equal(r.phase, 'summary')
  assert.deepEqual(r.scores, [0, 1, 0, 1])
})
