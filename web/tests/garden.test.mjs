import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Group } from 'three'
import { balls, yardBall, changeBall } from '../src/pets/yardBall.js'
import { ballMotion } from '../src/pets/ball.js'
import { garden, tilt } from '../src/pets/garden.js'

function playground(count) {
  const animals = Array.from({ length: count }, (_, i) => ({ kind: i % 3, root: new Group(), animate() {} }))
  const ball = new Group()
  ball.add(new Group(), new Group())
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
    let reachedCorner = false
    for (let frame = 0; frame < fps * 8; frame++) {
      if (frame === 0 || frame === fps / 5 || frame === fps / 2) {
        const position = ball.position.clone()
        scene.toss(frame === fps / 5 ? 0.96 : 0.04, frame === fps / 5 ? 0.9 : 0.45)
        scene.update(0)
        assert.ok(position.distanceTo(ball.position) < 1e-6)
      }
      const previous = animals.map(({ root }) => [root.position.clone(), root.rotation.y])
      const start = ball.position.clone()
      scene.update(dt)
      assert.ok(start.distanceTo(ball.position) < 25 * dt)
      if (ball.position.x < -3 && ball.position.z < 0) reachedCorner = true
      animals.forEach(({ root }, i) => {
        const [p, angle] = previous[i]
        p.sub(root.position)
        assert.ok(Math.hypot(p.x, p.z * tilt) <= 4.76 * root.scale.x * dt)
        assert.ok(Math.abs(root.rotation.y - angle) <= 3.25 * dt + 1e-6)
        assert.ok(Math.abs(root.position.x) < 3.8 && Math.abs(root.position.z * tilt) < 3.9)
      })
    }
    // A rebound can carry the ball away from the original target.
    assert.ok(reachedCorner)
    assert.ok(Math.abs(ball.position.x) < 3.8 && ball.position.z < 0)
    assert.ok(Math.abs(ball.position.y - ball.scale.y * 0.268) < 1e-6)
  })
}

test('pivots before moving and keeps travel aligned with the nose', () => {
  for (const count of [1, 3, 12]) {
    const { animals, scene } = playground(count)
    let travel = 0,
      sideways = 0
    for (let frame = 0; frame < 1200; frame++) {
      if ([30, 300, 340, 560, 780].includes(frame))
        scene.toss(frame % 3 ? 0.14 : 0.86, frame % 4 ? 0.8 : 0.48)
      const before = animals.map(({ root }) => root.position.clone())
      scene.update(1 / 60)
      animals.forEach(({ root }, i) => {
        const { x, z } = root.position.clone().sub(before[i])
        const yaw = root.rotation.y
        assert.ok(x * Math.sin(yaw) + z * Math.cos(yaw) >= -1e-8)
        travel += Math.hypot(x, z)
        sideways += Math.abs(x * Math.cos(yaw) - z * Math.sin(yaw))
      })
    }
    assert.ok(travel > 10)
    assert.ok(sideways / travel < 0.01)
  }
})

test('the same throws yield the same positions and facing at 30, 60 and 120 Hz', () => {
  function sample(fps) {
    const { animals, scene, ball } = playground(3)
    const result = []
    for (let i = 0; i < fps * 8; i++) {
      if (i === fps || i === fps * 3) scene.toss(i === fps ? 0.2 : 0.8, 0.64)
      scene.update(1 / fps)
      if ((i + 1) % (fps / 10) === 0) {
        result.push(...ball.position.toArray(), ...ball.children[1].quaternion.toArray())
        for (const { root } of animals) result.push(root.position.x, root.position.z, root.rotation.y)
      }
    }
    return result
  }
  const reference = sample(120)
  for (const fps of [30, 60])
    sample(fps).forEach((value, i) => assert.ok(Math.abs(value - reference[i]) < 1e-6))
})

test('a moving pet pushes a resting ball and the ball coasts to a stop', () => {
  for (const kind of [0, 1, 2]) {
    const { ball } = playground(1)
    const physics = ballMotion(ball)
    physics.resize(1, 12, 24)
    const pet = { kind, root: new Group() }
    const radius = ball.scale.y * 0.268
    const gap = 0.62 + [0.77, 0.59, 0.49][kind] + radius
    pet.root.position.set(ball.position.x, 0, ball.position.z - gap + 0.015)
    physics.contacts([{ pet, speed: 2, turn: 0 }], 1)
    assert.ok(ball.position.z - pet.root.position.z >= gap - 1e-6)
    const z = ball.position.z
    for (let i = 0; i < 240; i++) physics.step(1 / 120)
    assert.ok(ball.position.z > z + 0.3)
    const rest = ball.position.clone()
    physics.step(1 / 120)
    assert.ok(ball.position.equals(rest))
  }
})
test('a throw bounces, rolls and rebounds off the fence without leaving the yard', () => {
  const { ball } = playground(1)
  const physics = ballMotion(ball)
  physics.resize(0.7, 8, 15)
  const radius = ball.position.y
  physics.toss(3.55, ball.position.z, 0.6)
  let bounced = false,
    returned = false,
    landed = false
  for (let i = 0; i < 360; i++) {
    const prev = ball.position.clone()
    physics.step(1 / 120)
    physics.contacts([], 0.7)
    assert.ok(ball.position.x <= 8 * 0.49 - radius && ball.position.y >= radius)
    if (i > 10 && ball.position.y === radius) landed = true
    if (landed && ball.position.y > radius) bounced = true
    if (ball.position.x < prev.x) returned = true
  }
  assert.ok(bounced && returned)
  assert.equal(ball.position.y, radius)
})
test('the ball stays outside the paw area during play in a crowded yard', () => {
  const { scene, animals, ball } = playground(12)
  const scale = animals[0].root.scale.x
  const radius = ball.scale.y * 0.268
  for (let frame = 0; frame < 3600; frame++) {
    if (frame % 360 === 0) scene.toss(0.5 + 0.43 * Math.cos(frame), 0.64 + 0.2 * Math.sin(frame))
    scene.update(1 / 120)
    if (ball.position.y > radius + 0.001) continue
    for (const { root, kind } of animals) {
      const x = (ball.position.x - root.position.x) / scale,
        z = (ball.position.z - root.position.z) / scale
      const c = Math.cos(root.rotation.y),
        s = Math.sin(root.rotation.y)
      const d = Math.hypot(x * c - z * s, Math.max(0, Math.abs(x * s + z * c) - 0.6))
      assert.ok(d > [0.77, 0.59, 0.49][kind] + radius / scale - 0.05)
    }
  }
})

test('each ball has a distinct surface and switching preserves the throw and spin', () => {
  const ball = yardBall(new Group(), balls[0].id)
  const control = yardBall(new Group(), balls[0].id)
  const physics = [ball, control].map((b) => ballMotion(b))
  for (const motion of physics) {
    motion.resize(0.7, 8, 15)
    motion.toss(-2, -2, 0.75)
  }
  const patterns = new Set()
  for (const { id } of balls) {
    changeBall(ball, id)
    patterns.add(Buffer.from(ball.children[1].material.map.image.data).toString('base64'))
    for (let i = 0; i < 10; i++) for (const motion of physics) motion.step(1 / 120)
    assert.deepEqual(ball.position, control.position)
    assert.ok(ball.children[1].quaternion.equals(control.children[1].quaternion))
  }
  assert.equal(patterns.size, balls.length)
})
