import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Group } from 'three'
import { carrierMotion, interpolateView, samePet, viewDuration } from '../src/pets/transitions.js'
import { supper } from '../src/pets/supper.js'
import { parcel } from '../src/pets/parcel.js'

test('a profile update leaves the current model intact, a change of coat does not', () => {
  const pet = { kind: 1, coat: 3, ears: 0, bow: 2 }
  assert.ok(samePet(pet, { ...pet, name: 'Кекс' }))
  assert.ok(!samePet(pet, { ...pet, coat: 1 }))
  assert.ok(!samePet(null, pet))
})

test('reversing a camera move starts with the actual intermediate view', () => {
  const home = { height: 6, floor: 0.66, elevation: 3.4 }
  const edit = { height: 8.2, floor: 0.46, elevation: 3.4 }
  const partial = interpolateView(home, edit, 0.12)
  assert.ok(partial.height > home.height && partial.height < edit.height)
  assert.deepEqual(interpolateView(partial, home, 0), partial)
  assert.deepEqual(interpolateView(partial, home, viewDuration), home)
  assert.deepEqual(interpolateView(home, edit, 1), edit)
})

for (const fps of [20, 60, 120]) {
  test('an immediate send waits for the latch and failed delivery returns at ' + fps + ' fps', () => {
    const advance = carrierMotion(false)
    const dt = 1 / fps
    let previous = 0
    for (let i = 1; i <= 3 * fps; i++) {
      const { closed, latched, travel } = advance(dt, true)
      if (latched > 0) assert.equal(closed, 1)
      if (travel > 0) assert.equal(latched, 1)
      assert.ok(travel >= previous && travel - previous <= 1.5 * dt)
      previous = travel
    }
    assert.equal(previous, 1)
    assert.ok(advance(dt, false).travel > 0.9)
    for (let i = 0; i < fps; i++) advance(dt, false)
    assert.equal(advance(0, false).travel, 0)
  })
}

test('reduced motion skips the carrier swing and travel', () => {
  const advance = carrierMotion(true)
  assert.deepEqual(advance(0, false), { closed: 1, latched: 1, travel: 0 })
  assert.equal(advance(0, true).travel, 1)
})

test('parcel actions follow the appearance of the pet', () => {
  const reveal = parcel(new Group(), { root: new Group(), kind: 1 }, true, false)
  assert.equal(reveal(0), false)
  assert.equal(reveal(0.35), false)
  assert.equal(reveal(1), true)
})

test('the bowl enters and withdraws before the end of the meal', () => {
  const room = new Group()
  const feed = supper(room, 1)
  const head = new Group()
  const bowl = room.children[0]
  assert.equal(feed(0, 0, head), false)
  assert.equal(bowl.scale.x, 0)
  feed(1, 0, head)
  assert.equal(bowl.scale.x, 1)
  assert.equal(feed(3.2, 0, head), false)
  assert.ok(bowl.scale.x > 0 && bowl.scale.x < 1)
  assert.equal(feed(3.4, 0, head), true)
  assert.equal(bowl.scale.x, 0)
})
