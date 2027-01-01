import test from 'node:test'
import assert from 'node:assert/strict'
import { phone, play } from './local.js'
import { defaults, decks, buildDeck, familyThemes, splitGenerated, maxLevelSize } from './decks.js'

const deck = buildDeck(Object.keys(decks), [])

test('all built-in prompts fit the room limits', () => {
  assert.ok(!familyThemes.includes('18+'))
  assert.ok(decks['18+'])
  for (const name of Object.keys(decks)) {
    const groups = buildDeck([name], [])
    assert.ok(groups.every(g => g.length >= 100), name)
  }
  assert.equal(deck.flat().length, Object.keys(decks).length * 300)
  assert.ok(deck.every(group => group.length + 500 <= maxLevelSize && group.every(w => w.length <= 60)))
})

test('AI count keeps the remainder and sorted levels', () => {
  for (const size of [5, 7, 45, 100, 300, 499, 500]) {
    const cards = Array.from({ length: size }, (_, i) => 'Номер ' + i)
    const groups = buildDeck(['Свои'], splitGenerated(cards))
    assert.deepEqual(groups.flat(), cards)
    assert.equal(groups[0].length, Math.ceil(size / 3))
    assert.equal(groups[2].length, Math.floor(size / 3))
  }
})

test('risk, clock cutoff, shared last word and corrections', () => {
  let r = phone('Саша')
  const act = (a, b, now = 0) => { r = play(r, a, b, now) }
  act('start', { options: { ...defaults, goal: 1 }, deck })
  act('begin')
  assert.equal(r.choices.length, 3)
  act('choose', { index: 1 })
  act('mark', { target: 0 })
  assert.deepEqual(r.scores, [2, 0])
  act('choose', { index: 1 }, 60000)
  assert.equal(r.phase, 'summary')
  act('next')
  act('begin')
  act('choose', { index: 2 })
  act('tick', {}, 60001)
  assert.equal(r.phase, 'last')
  act('mark', { target: 1 })
  assert.equal(r.phase, 'end')
  assert.deepEqual(r.scores, [2, 3])
  act('revise', { index: 0, target: 0 })
  assert.deepEqual(r.scores, [5, 0])
})

test('actor and guesser both score in solo mode', () => {
  let r = play(phone(), 'format', { mode: 'solo', count: 1 })
  r = play(r, 'start', { options: { ...defaults, level: 'easy', theatre: true }, deck })
  r = play(r, 'begin')
  r = play(r, 'mark', { target: 2 })
  assert.deepEqual(r.scores, [2, 0, 2, 0])
})

test('solo skip costs the actor a point even with team penalties off', () => {
  let r = play(phone(), 'format', { mode: 'solo', count: 1 })
  r = play(r, 'start', { options: { ...defaults, level: 'easy', penalty: false }, deck })
  r = play(r, 'begin')
  r = play(r, 'mark', { target: -1 })
  assert.deepEqual(r.scores, [-1, 0, 0, 0])
})
