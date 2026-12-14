import assert from 'node:assert/strict'
import test from 'node:test'
import { localRoom, localView, updateLocal } from './localRoom.js'

const roles = [{ art: 1, name: 'Мирный житель' }, { art: 0, name: 'Мафия' }]

test('single phone hands out one card at a time and keeps the original assignments', () => {
  let room = localRoom(roles)
  const act = (action, fields) => { room = updateLocal(room, action, fields) }
  for (const name of ['Лена', 'Миша', 'Оля', 'Ира']) act('guest', { name })
  assert.throws(() => act('guest', { name: ' лена ' }))
  act('guest', { name: 'Илья' })
  act('remove_guest', { name: 'Илья' })
  act('count', { name: 'Мафия', count: 1 })
  act('images', { images: { 'Мафия': 'custom' } })
  act('add', { name: 'Гость', text: 'Текст' })
  assert.deepEqual(room.cards.map(c => c.count), [2, 1, 1])
  act('deal', { pin: '0123' })
  const cards = []
  for (let seat = 1; seat <= 4; seat++) {
    const view = localView(room)
    assert.equal(view.passing.current.seat, seat)
    assert(!view.notes && !view.players && !view.passing.pin && !view.cards)
    cards.push(view.passing.current)
    act('next')
  }
  assert(!localView(room).passing.current)
  assert.throws(() => act('unlock', { pin: '1234' }))
  assert.throws(() => act('deal', { pin: '1234' }))
  act('unlock', { pin: '0123' })
  assert.deepEqual(localView(room).players, cards)
  assert.equal(cards.find(p => p.card.art === 0).card.image, 'custom')
  assert.equal(new Set(cards.filter(p => p.card.art === 1).map(p => p.card.variant)).size, 2)
  act('notes', { notes: 'Ночь' })
  act('show', { seat: 3, pin: '4321' })
  assert(!localView(room).notes)
  assert.deepEqual(localView(room).passing.current, cards[2])
  act('next')
  act('unlock', { pin: '4321' })
  assert.equal(room.notes, 'Ночь')
  act('close')
  assert.equal(room, null)
})

test('single phone checks the number of seats and respects manual counts', () => {
  let room = localRoom(roles)
  for (let i = 0; i < 24; i++) room = updateLocal(room, 'guest', { name: String(i) })
  assert.throws(() => updateLocal(room, 'guest', { name: '25' }))
  room = updateLocal(room, 'count', { name: 'Мирный житель', count: 2 })
  room = updateLocal(room, 'remove_guest', { name: '3' })
  assert.equal(room.cards[0].count, 2)
  assert.throws(() => updateLocal(room, 'deal', { pin: '1234' }))
  assert.equal(updateLocal(room, 'auto').cards[0].count, 23)
})

test('finish resets secrets, retains the setup and swaps the local host with a player', () => {
  let room = localRoom(roles)
  const act = (action, fields) => { room = updateLocal(room, action, fields) }
  act('guest', { name: 'Лена' })
  act('guest', { name: 'Вера' })
  act('add', { name: 'Артист' })
  act('images', { images: { Артист: 'portrait' } })
  const setup = room
  act('deal', { pin: '0123' })
  assert.throws(() => act('finish'))
  act('next')
  act('next')
  act('unlock', { pin: '0123' })
  act('notes', { notes: 'Заметка' })
  act('finish')
  assert.deepEqual(room, { ...setup, round: 2 })
  assert.throws(() => act('swap_host', { name: 'Лена', former: 'Вера' }))
  act('swap_host', { name: 'Лена', former: 'Илья' })
  assert.equal(room.members[0].name, 'Лена')
  act('deal', { pin: '3456' })
  assert.deepEqual(room.players.map(p => p.name), ['Илья', 'Вера'])
  assert.equal(room.players.find(p => p.card.name === 'Артист').card.image, 'portrait')
  assert.throws(() => act('unlock', { pin: '0123' }))
  act('next')
  act('next')
  act('finish')
  act('swap_host', { name: 'Вера' })
  assert.deepEqual(room.members.map(m => m.name), ['Вера', 'Илья', 'Лена'])
  assert.equal(room.round, 3)
  assert.equal(room.notes, '')
  assert.ok(!room.players && !room.passing)
})
