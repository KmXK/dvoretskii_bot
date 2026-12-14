import test from 'node:test'
import assert from 'node:assert/strict'
import { singlePhone, localAction } from './local.js'

const packs = { test: { words: ['кран', 'йод', 'нос', 'санки', 'пешка'] } }

test('a shared phone handles the whole game without fetching any new cards', () => {
  let r = singlePhone('test', 'Лена')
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
  assert.deepEqual(r.scores, [3, 4])
  act('reset')
  assert.equal(r.phase, 'lobby')
  assert.equal(r.players[1].name, 'Ира')
  act('leave')
  assert.equal(r, null)
})

test('shared devices cannot start with a single player on a team', () => {
  let r = singlePhone('test')
  r = localAction(r, 'teams', { count: 3 })
  assert.equal(localAction(r, 'start', {}, packs, 0).phase, 'lobby')
})
