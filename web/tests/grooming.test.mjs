import { test } from 'node:test'
import assert from 'node:assert/strict'
import { SphereGeometry, Vector3 } from 'three'
import { dirt } from '../src/pets/fur.js'

function coat() {
  const mesh = new SphereGeometry(1, 64, 32)
  mesh.translate(0, 1, 0)
  return dirt('body', true, mesh)
}

const front = new Vector3(0, 1, 1)
const back = new Vector3(0, 1, -1)

test('a wipe is local, scores only once, and allows brushing before the other side is washed', () => {
  const mask = coat()
  const original = mask.texture.image.data.slice()
  assert.equal(mask.stroke(front, 0.3, 'brush'), 0)
  const score = mask.stroke(front, 0.32, 'sponge')
  assert.ok(score > 0 && score < mask.total)
  assert.equal(mask.stroke(front, 0.32, 'sponge'), 0)
  assert.ok(mask.stroke(front, 0.27, 'brush') > 0)
  assert.equal(mask.stroke(back, 0.27, 'brush'), 0)
  assert.ok(mask.stroke(back, 0.32, 'sponge') > 0)
  mask.reset(true)
  assert.deepEqual(mask.texture.image.data, original)
  mask.reset(false)
  assert.ok(mask.texture.image.data.every((byte) => !byte))
})

test('foam fades without bringing dirt back and the final rinse clears residue', () => {
  const mask = coat()
  const data = mask.texture.image.data
  const channel = (offset) => data.some((byte, i) => i % 4 === offset && byte > 0)
  mask.stroke(front, 0.41, 'foam')
  assert.ok(channel(1))
  for (let i = 0; i < 120; i++) mask.fade(1 / 60)
  assert.ok(!channel(1) && channel(0))
  assert.equal(mask.stroke(front, 0.41, 'foam'), 0)
  mask.rinse()
  for (let i = 0; i < 120; i++) mask.fade(1 / 60)
  assert.ok(!channel(0) && !channel(1))
})

test('brushing rewards new surface and preserves combed fur when switching tools', () => {
  const mask = coat()
  mask.stroke(front, 0.41, 'sponge')
  assert.ok(mask.stroke(front, 0.28, 'brush') > 0)
  assert.equal(mask.stroke(front, 0.28, 'brush'), 0)
  assert.ok(mask.brushedSurface)
  mask.stroke(front, 0.35, 'foam')
  const data = mask.texture.image.data
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 2] >= 128) {
      assert.equal(data[i + 1], 0)
      assert.equal(data[i + 3], 0)
    }
  }
  assert.equal(mask.stroke(back, 0.28, 'brush'), 0)
  assert.equal(mask.brushedSurface, false)
  mask.reset(true)
  mask.stroke(front, 0.41, 'sponge')
  assert.ok(mask.stroke(front, 0.28, 'brush') > 0)
})

test('the final wash wets the remaining dirt but leaves brushed patches dry', () => {
  const mask = coat()
  const data = mask.texture.image.data
  mask.stroke(front, 0.41, 'sponge')
  mask.stroke(front, 0.3, 'brush')
  const before = data.slice()
  mask.rinse()
  for (let i = 0; i < 60; i++) mask.fade(1 / 60)
  let wet = 0,
    dry = 0,
    edge = 0
  for (let i = 0; i < data.length; i += 4) {
    if (before[i] > 200) {
      assert.equal(data[i], 0)
      assert.ok(data[i + 3] > 180)
      wet++
    }
    if (before[i + 2] >= 128) {
      assert.equal(data[i + 3], 0)
      dry++
    }
    if (before[i + 2] > 0 && before[i + 2] < 128 && data[i + 3] > 0) edge++
  }
  assert.ok(wet && dry && edge)
})

test('brushing dries the clean muzzle, and replay restores its damp coat', () => {
  const mask = dirt('head', true, new SphereGeometry(1, 64, 32))
  const { data, width } = mask.texture.image
  const nose = 4 * (width / 2 + width * (width / 2 + width * (width - 1)))
  assert.equal(data[nose], 0)
  assert.ok(data[nose + 3] > 0)
  mask.stroke(new Vector3(0, 0, 1), 0.28, 'brush')
  assert.equal(data[nose + 3], 0)
  mask.reset(true)
  assert.ok(data[nose + 3] > 0)
  mask.reset(false)
  assert.ok(data.every((byte) => !byte))
})
