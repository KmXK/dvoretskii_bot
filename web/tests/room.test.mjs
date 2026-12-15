import { test } from 'node:test'
import assert from 'node:assert/strict'
import { backdrop, photoCrop, roomView } from '../src/pets/room.js'

test('the floor stays below the walls for both interior formats, even on wide screens', () => {
  for (const [w, h] of [
    [320, 568],
    [390, 844],
    [672, 800],
    [430, 932],
  ]) {
    for (const image of [
      { width: 1024, height: 1536 },
      { width: 508, height: 1024 },
    ]) {
      const [x, y, width, height] = photoCrop(image, w, h, false)
      assert.ok(Math.abs(x + width / 2 - w / 2) < 0.01)
      assert.ok(Math.abs(y + height / 2 - h / 2) < 0.01)
      for (const mode of ['home', 'studio', 'edit', 'meal']) {
        const { floor } = roomView(mode, false, w, h)
        assert.ok(floor * h > y + height * 0.48 + 0.08 * h)
      }
    }
  }
  assert.match(backdrop('room', false), /center 50%/)
  assert.match(backdrop('yard', true), /center 0%/)
  assert.ok(photoCrop({ width: 508, height: 1024 }, 672, 800, true)[1] === 0)
})

test('feeding keeps the home camera and the floor fixed', () => {
  for (const tall of [true, false]) {
    for (const [w, h] of [
      [320, 568],
      [390, 844],
      [672, 800],
    ]) {
      assert.deepEqual(roomView('meal', tall, w, h), roomView('home', tall, w, h))
    }
  }
})
