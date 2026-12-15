import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Group, FrontSide, BackSide, Vector3 } from 'three'
import { leaf, bend } from '../src/pets/leaf.js'
import { parcel } from '../src/pets/parcel.js'
import { supper } from '../src/pets/supper.js'

test('the two printed sides move together from right to left around the spine', () => {
  const parent = new Group()
  const front = leaf(parent, FrontSide)
  const back = leaf(parent, BackSide, front.geometry)
  const { widthSegments: cols, heightSegments: rows } = front.geometry.parameters
  const p = back.geometry.attributes.position
  for (const fraction of [0, 0.25, 0.5, 0.75, 1]) {
    bend(front, fraction, 1)
    for (let row = 0; row <= rows; row++) {
      const start = row * (cols + 1)
      assert.equal(p.getX(start), 0)
      assert.equal(p.getZ(start), 0)
      if (fraction === 0 || fraction === 1) assert.equal(p.getX(start + cols), 1 - 2 * fraction)
      if (fraction === 0.5) assert.ok(p.getZ(start + cols) > 0.65)
      let length = 0
      for (let i = start; i < start + cols; i++) {
        length += Math.hypot(p.getX(i + 1) - p.getX(i), p.getZ(i + 1) - p.getZ(i))
      }
      assert.ok(Math.abs(length - 1) < 0.1)
    }
  }
})

test('the delivery works without a pet and the pet rises only after the lid lifts', () => {
  const parent = new Group()
  const closed = parcel(parent, undefined, false, false)
  closed(0)
  closed(2)
  const pet = { root: new Group(), kind: 0 }
  const open = parcel(parent, pet, true, false)
  open(0)
  assert.equal(pet.root.visible, false)
  open(0.5)
  assert.equal(pet.root.visible, true)
  const middle = pet.root.position.y
  open(1.2)
  assert.ok(pet.root.position.y > middle)
  const final = pet.root.getWorldPosition(new Vector3())
  for (const [opening, still] of [
    [true, true],
    [false, false],
  ]) {
    const show = parcel(parent, pet, opening, still)
    show(0)
    assert.deepEqual(pet.root.getWorldPosition(new Vector3()), final)
  }
})

for (const kind of [0, 1, 2]) {
  test('meal leaves an empty bowl after four bites for kind ' + kind, () => {
    const parent = new Group()
    const eat = supper(parent, kind)
    const head = new Group()
    const counts = []
    for (const time of [0, 1.1, 1.54, 1.98, 2.42, 3]) {
      eat(time, 1, head)
      let count = 0
      parent.traverseVisible((obj) => {
        if (obj.isMesh) count++
      })
      counts.push(count)
    }
    for (let i = 0; i < 4; i++) assert.ok(counts[i] > counts[i + 1])
    assert.equal(counts[4], counts[5])
    assert.ok(counts[5] > 0)
  })
}
