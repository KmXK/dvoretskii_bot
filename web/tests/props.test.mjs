import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Group, FrontSide, BackSide, Vector3 } from 'three'
import { leaf, bend } from '../src/pets/leaf.js'
import { parcel } from '../src/pets/parcel.js'
import { feedingPose, supper } from '../src/pets/supper.js'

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

// Local lip centres measured on the sculpted heads, before their model scales.
for (const [kind, y, z, sy, sz] of [
  [0, -0.416, 0.629, 1.014, 0.918],
  [1, -0.392, 0.929, 0.973, 0.892],
  [2, -0.278, 0.733, 0.938, 0.829],
]) {
  function petHead() {
    const head = new Group()
    head.scale.set(1, sy, sz)
    head.userData.mouth = new Vector3(0, y, z)
    return head
  }
  test('meal leaves an empty bowl after four bites for kind ' + kind, () => {
    const parent = new Group()
    const eat = supper(parent, kind)
    const head = petHead()
    const counts = []
    for (const time of [0, 1.1, 1.54, 1.98, 2.42, 3]) {
      eat(time, feedingPose(time), head)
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

  test('the mouth reaches every layer of food without moving the feet for kind ' + kind, () => {
    const root = new Group()
    root.rotation.y = 1.2
    root.scale.setScalar(0.91)
    const head = petHead(),
      meal = new Group()
    root.add(head, meal)
    const eat = supper(meal, kind)
    const dish = meal.children[0]
    const paw = root.localToWorld(new Vector3(0.3, 0, 0.7))
    let previous = Infinity
    for (const age of [0.81, 1.25, 1.69, 2.13]) {
      head.rotation.set(0.1, 0.18, -0.09)
      head.position.set(0, 1.5, 0.7)
      eat(age, feedingPose(age), head)
      const world = head.localToWorld(head.userData.mouth.clone())
      const mouth = dish.worldToLocal(world.clone())
      assert.ok(Math.hypot(mouth.x, mouth.z) < 0.1)
      assert.ok(mouth.y < previous)
      previous = mouth.y
      let nearest = Infinity
      dish.traverseVisible((obj) => {
        if (!obj.isMesh || obj.parent === dish) return
        const point = new Vector3()
        const vertices = obj.geometry.attributes.position
        obj.updateWorldMatrix(true, false)
        for (let i = 0; i < vertices.count; i++) {
          point.fromBufferAttribute(vertices, i).applyMatrix4(obj.matrixWorld)
          nearest = Math.min(nearest, world.distanceTo(point))
        }
      })
      assert.ok(nearest < 0.09, 'gap at ' + age + 's: ' + nearest)
      assert.deepEqual(root.localToWorld(new Vector3(0.3, 0, 0.7)), paw)
    }
  })
}
