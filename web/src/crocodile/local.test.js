import test from 'node:test'
import assert from 'node:assert/strict'
import { phone, play } from './local.js'
import { defaults, decks, buildDeck } from './decks.js'

const deck = buildDeck(Object.keys(decks), [])

test('all built-in prompts fit the room limits', () => {
  assert.ok(deck.every(group => group.length > 80 && group.every(w => w.length <= 60)))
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
