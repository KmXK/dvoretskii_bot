import test from 'node:test'
import assert from 'node:assert/strict'
import { categories, createLocalGame, localAction, localView } from './localGame.js'

function start(count = 3, secret = true, size = 3) {
  return createLocalGame({ names: Array(size).fill(''), count, secret, groups: ['Город'] })
}

function deal(game) {
  for (const seat of game.queue) game = localAction(game, 'ready', { seat })
  assert.equal(game.phase, 'talk')
  return game
}

function vote(game, targets) {
  for (const target of targets) game = localAction(game, 'vote', { seat: game.queue[0], target })
  return game
}

test('deal shows one role, rejects stale confirmations and forgets the cards during discussion', () => {
  const game = start(1)
  assert.ok(categories['Город'].includes(game.location))
  assert.equal(localAction(game, 'ready', { seat: 2 }), game)
  const next = localAction(game, 'ready', { seat: 1 })
  assert.equal(localAction(next, 'ready', { seat: 1 }), next)
  assert.equal(localView(next).room.turn, 2)
  const { room } = localView(deal(next))
  assert.equal(room.location, null)
  assert.ok(room.roster.every(p => p.spy === null))
  assert.ok(!('spies' in room))
  assert.ok(room.roster.some(p => p.seat === room.speaker))
})

test('open decision, remaining locals win and all roles are shown', () => {
  const game = deal(start(1, false))
  const vote = localAction(game, 'begin')
  const done = localAction(vote, 'vote', { target: game.spies[0] })
  assert.equal(done.winner, 'locals')
  const { room } = localView(done)
  assert.equal(room.roster.filter(p => p.spy).length, 1)
  assert.equal(room.location, game.location)
})

test('secret ballots are sequential, hide previous choices and leave the final vote to the jury', () => {
  const game = localAction(deal(start()), 'begin')
  assert.equal(vote(game, [1]), game)
  const second = vote(game, [3])
  assert.equal(localView(second).room.turn, 2)
  assert.ok(!('votes' in localView(second).room))
  const talk = vote(second, [3, 1])
  assert.equal(talk.phase, 'talk')
  const final = localAction(talk, 'begin')
  assert.deepEqual(final.queue, [3])
  const done = vote(final, [2])
  assert.equal(done.winner, 'spies')
  assert.equal(done.roster.find(p => p.active).seat, 1)
})

test('tie only admits the leaders then resolves by lot', () => {
  const game = localAction(deal(start(4, true, 4)), 'begin')
  const runoff = vote(game, [2, 1, 2, 1])
  assert.deepEqual(runoff.runoff, [2, 1])
  assert.equal(vote(runoff, [3]), runoff)
  const next = vote(runoff, [2, 1, 2, 1])
  assert.equal(next.phase, 'talk')
  assert.match(next.events[0], /Жребий/)
})

test('random role count fits the roster, including 12 seats', () => {
  const game = start(0, true, 12)
  assert.equal(game.count, 0)
  assert.ok(game.spies.length > 0 && game.spies.length <= 12)
  assert.equal(new Set(game.spies).size, game.spies.length)
})

test('four players and three spies can break a second open final tie by lot', () => {
  let game = deal(start(3, false, 4))
  for (const target of [4, 3]) game = vote(localAction(game, 'begin'), [target])
  game = localAction(localAction(game, 'begin'), 'tie')
  assert.deepEqual(game.runoff, [1, 2])
  game = localAction(game, 'tie')
  assert.equal(game.phase, 'end')
  assert.match(game.events.at(-1), /Жребий/)
})
