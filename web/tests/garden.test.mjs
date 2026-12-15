import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Group } from 'three'
import { garden, tilt } from '../src/pets/garden.js'

function playground(count) {
  const animals = Array.from({ length: count }, () => ({ root: new Group(), animate() {} }))
  const ball = new Group()
  ball.add(new Group(), new Group(), new Group())
  const scene = garden(animals, ball)
  scene.resize(7.6, 16.45)
  scene.update(0)
  return { animals, ball, scene }
}

test('adding pets makes them smaller and gives each a separate starting spot', () => {
  const { animals } = playground(12)
  const scale = animals[0].root.scale.x
  assert.ok(scale < playground(1).animals[0].root.scale.x)
  for (const { root } of animals) {
    for (const other of animals) {
      if (root === other.root) continue
      assert.ok(root.position.distanceTo(other.root.position) > scale * 3)
    }
  }
})

for (const fps of [30, 60, 120]) {
  test(`repeated mid-flight throws keep ball and pets continuous at ${fps} fps`, () => {
    const { animals, ball, scene } = playground(12)
    const dt = 1 / fps
    for (let frame = 0; frame < fps * 8; frame++) {
      if (frame === 0 || frame === fps / 5 || frame === fps / 2) {
        const position = ball.position.clone()
        scene.toss(frame === fps / 5 ? 0.96 : 0.04, frame === fps / 5 ? 0.9 : 0.45)
        scene.update(0)
        assert.ok(position.distanceTo(ball.position) < 1e-6)
      }
      const previous = animals.map(({ root }) => [root.position.clone(), root.rotation.y])
      scene.update(dt)
      animals.forEach(({ root }, i) => {
        const [p, angle] = previous[i]
        p.sub(root.position)
        assert.ok(Math.hypot(p.x, p.z * tilt) <= 4.76 * root.scale.x * dt)
        assert.ok(Math.abs(root.rotation.y - angle) <= 3.25 * dt + 1e-6)
        assert.ok(Math.abs(root.position.x) < 3.8 && Math.abs(root.position.z * tilt) < 3.9)
      })
    }
    assert.ok(ball.position.x < -3 && ball.position.z < 0)
    assert.ok(Math.abs(ball.position.y - ball.scale.y * 0.268) < 1e-6)
  })
}
