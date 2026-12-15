import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  DataUtils,
  Group,
  LinearFilter,
  Matrix4,
  OneMinusSrcAlphaFactor,
  PerspectiveCamera,
  Ray,
  Vector3,
  ZeroFactor,
} from 'three'
import { garden } from '../src/pets/garden.js'
import { height, unit, width, depth, edgeX, edgeZ, placementMarker } from '../src/pets/parkModel.js'
import { fingerRay, parkInput, obstaclesFromDepth } from '../src/pets/parkInput.js'
import { parkXR, tablePose } from '../src/pets/parkXR.js'
import { handColour, predictHand, refineHand } from '../src/pets/parkHandMask.js'
import { depthMask } from '../src/pets/parkDepth.js'
import { parkCamera } from '../src/pets/parkCamera.js'

function setup() {
  const animal = { kind: 1, root: new Group(), animate() {} }
  const ball = new Group().add(new Group(), new Group())
  const play = { obstacles: [] }
  const motion = garden([animal], ball, play)
  motion.resize(width, height)
  motion.update(0)
  return {
    play,
    animal,
    input: parkInput([animal], play),
    position: animal.root.position,
    step(frames) {
      for (let i = 0; i < frames; i++) motion.update(1 / 60)
    },
  }
}

test('two contacts carry one pet, suppress taps, cap travel and land after cancellation', () => {
  const { input, position, step, play } = setup()
  const touch = (id, x, down) =>
    input.touch(id, new Ray(new Vector3(x, 6, 0), new Vector3(0, -1, 0)), x, 0, down)
  touch(1, -0.5, true)
  assert.ok(!play.held)
  touch(2, 0.5, true)
  step(20)
  assert.ok(position.y > 1)
  touch(1, 21, false)
  touch(2, 22, false)
  step(4)
  assert.ok(position.x > 2 && position.x < width / 2)
  assert.ok(!input.release(1, true))
  assert.ok(!input.release(2))
  step(30)
  assert.equal(position.y, 0)
  touch(3, -2, true)
  assert.equal(input.release(3).x, -2)
})

test('pinching needs proximity and a fresh gesture, with a wider threshold for release', () => {
  const { input, position, step, play, animal } = setup()
  const pinch = (x, y, mm) => {
    const half = mm / (2000 * unit)
    input.hand(new Vector3(x - half, y, 0), new Vector3(x + half, y, 0))
  }
  pinch(7, 1, 12)
  pinch(0, 1, 12)
  assert.ok(!play.held)
  pinch(0, 1, 60)
  pinch(0, 1, 20)
  assert.equal(play.held.animal, animal)
  pinch(1, 4, 33)
  step(20)
  assert.ok(position.y > 2.8)
  assert.equal(position.x, 1)
  pinch(1, 4, 52)
  assert.ok(!play.held)
  step(45)
  assert.equal(position.y, 0)
  pinch(1, 1, 20)
  assert.ok(play.held)
  input.hand()
  step(20)
  assert.equal(position.y, 0)
  assert.ok(!play.held)
})

test('steers away from a new obstacle and approaches a call after it disappears', () => {
  const { play, position, step } = setup()
  const at = position.clone()
  play.lure = at
  play.obstacles.push({ x: at.x - 0.1, z: at.z, radius: 0.7 })
  step(140)
  assert.ok(position.distanceTo(at) > 1)
  play.obstacles = []
  step(260)
  assert.ok(position.distanceTo(at) < 0.7)
})

test('camera depth is transformed into the park, excluding table, missing values and high returns', () => {
  const camera = new PerspectiveCamera(50, 1, 0.02, 10)
  camera.position.set(1, 0.65, 1)
  camera.rotation.x = -Math.PI / 2
  camera.updateMatrixWorld()
  const view = {
    projectionMatrix: camera.projectionMatrix.elements,
    transform: { matrix: camera.matrixWorld.elements },
  }
  const inverse = new Matrix4().makeScale(unit, unit, unit).setPosition(1, 0, 1).invert()
  const sample = (value) => obstaclesFromDepth(view, { getDepthInMeters: () => value }, inverse)
  for (const distance of [0, 0.65, 0.68, 0.33]) assert.deepEqual(sample(distance), [])
  const obstacles = obstaclesFromDepth(
    view,
    {
      getDepthInMeters: (u, v) => (u > 0.55 && u < 0.68 && v > 0.5 && v < 0.6 ? 0.56 : 0.65),
    },
    inverse,
  )
  assert.ok(obstacles.length > 0)
  for (const { x, z } of obstacles) assert.ok(x > 0 && x < 3 && z > 0 && z < 2)
})

test('placement skips lost poses and vertical surfaces', () => {
  const wall = { transform: { matrix: new Matrix4().makeRotationX(Math.PI / 2).elements } }
  const table = { transform: { matrix: new Matrix4().elements, position: new Vector3(1, 2, 3) } }
  const frame = (...poses) => ({ getHitTestResults: () => poses.map((pose) => ({ getPose: () => pose })) })
  assert.equal(tablePose(frame(null, wall)), undefined)
  assert.equal(tablePose(frame(wall, table)), table.transform.position)
})

function withNavigator(t, value) {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator')
  Object.defineProperty(globalThis, 'navigator', {
    configurable: true,
    value,
  })
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'navigator', original)
    else delete globalThis.navigator
  })
}

test('AR keeps the park fixed after placement, handles tracking loss and restores the preview', async (t) => {
  const { input, play } = setup()
  const session = new EventTarget()
  const park = new Group(),
    marker = placementMarker()
  marker.geometry.computeBoundingBox()
  const footprint = marker.geometry.boundingBox.getSize(new Vector3())
  assert.ok(Math.abs(footprint.x - edgeX * 2 * unit) < 1e-6)
  assert.ok(Math.abs(footprint.z - edgeZ * 2 * unit) < 1e-6)
  const modes = []
  let cancelled = false
  Object.assign(session, {
    inputSources: [],
    async requestReferenceSpace() {
      return {}
    },
    async requestHitTestSource() {
      return {
        cancel() {
          cancelled = true
        },
      }
    },
    async end() {
      session.dispatchEvent(new Event('end'))
    },
  })
  const xr = {
    setReferenceSpaceType() {},
    setFramebufferScaleFactor() {},
    getReferenceSpace() {
      return {}
    },
    async setSession() {},
  }
  withNavigator(t, { xr: { requestSession: async () => session } })
  const controller = parkXR({ xr }, {}, park, marker, input, play, (mode) => modes.push(mode))
  const transform = { matrix: new Matrix4().elements, position: new Vector3(0, 0, -0.5) }
  const frame = {
    getHitTestResults: () => [{ getPose: () => ({ transform }) }],
    getViewerPose: () => ({ transform: { position: new Vector3(0, 0.3, 0) } }),
  }
  await controller.start()
  controller.update(frame, 0)
  assert.ok(marker.visible && !park.visible)
  controller.update({ getViewerPose: () => null }, 16)
  controller.place()
  assert.equal(park.visible, false)
  controller.update(frame, 32)
  controller.place()
  transform.position.x = 2
  const heading = park.rotation.y
  controller.update(frame, 64)
  assert.equal(park.position.x, 0)
  assert.equal(park.rotation.y, heading)
  assert.equal(park.scale.x, unit)
  const hand = (span) => ({
    hand: new Map([
      ['thumb-tip', -span],
      ['index-finger-tip', span],
    ]),
  })
  frame.getJointPose = (x) => ({ transform: { position: new Vector3(x, 0.05, -0.5) } })
  session.inputSources = [hand(0.03), hand(0.007)]
  controller.update(frame, 70)
  assert.ok(play.held?.hand)
  session.inputSources.pop()
  controller.update(frame, 75)
  assert.equal(play.held, null)
  controller.scan()
  controller.update(frame, 80)
  controller.place()
  assert.equal(park.position.x, 2)
  assert.notEqual(park.rotation.y, heading)
  assert.equal(park.rotation.y, marker.rotation.y)
  await controller.stop()
  assert.ok(cancelled && park.visible && !controller.active)
  assert.equal(park.scale.x, 1)
  assert.equal(park.position.length(), 0)
  assert.equal(modes.at(-1), 'preview')
})

test('twelve pets fit at full size in three rows and stay on the lawn through a game of fetch', () => {
  const animals = Array.from({ length: 12 }, (_, i) => ({ kind: i % 3, root: new Group(), animate() {} }))
  const ball = new Group().add(new Group(), new Group())
  const motion = garden(animals, ball, { obstacles: [] })
  motion.resize(width, height)
  motion.update(0)
  const fullSize = setup().animal.root.scale.x
  const starts = animals.map(({ root }) => root.position.clone())
  assert.equal(new Set(starts.map((p) => p.z)).size, 3)
  assert.equal(new Set(starts.map((p) => p.x)).size, 4)
  for (const [i, start] of starts.entries()) {
    assert.equal(animals[i].root.scale.x, fullSize)
    for (const other of starts.slice(i + 1)) assert.ok(start.distanceTo(other) > 3.5 * fullSize)
  }
  for (let frame = 0; frame < 900; frame++) {
    if (frame === 180) motion.toss(0.08, 0.46)
    if (frame === 540) motion.toss(0.92, 0.86)
    motion.update(1 / 60)
    for (const { root } of animals) {
      assert.ok(Math.abs(root.position.x) + 1.8 * fullSize < width / 2)
      assert.ok(Math.abs(root.position.z) + 1.8 * fullSize < depth / 2)
    }
  }
})

function depthFixture() {
  const park = new Group()
  const camera = new PerspectiveCamera(50, 1, 0.02, 10)
  camera.position.y = 0.65
  camera.rotation.x = -Math.PI / 2
  camera.updateMatrixWorld()
  const view = {
    projectionMatrix: camera.projectionMatrix.elements,
    transform: { matrix: camera.matrixWorld.elements },
  }
  const pixels = new Uint16Array(9 * 9).fill(650)
  const depth = {
    width: 9,
    height: 9,
    data: pixels.buffer,
    rawValueToMeters: 0.001,
    normDepthBufferFromNormView: { matrix: new Matrix4().elements },
  }
  const mask = depthMask(park, 0)
  return { park, view, pixels, depth, mask }
}

test('noisy table, isolated pixels and brief spikes leave the grass intact', () => {
  const { view, pixels, depth, mask } = depthFixture()
  const data = () => mask.mesh.material.uniforms.image.value.image.data
  for (let frame = 0; frame < 10; frame++) {
    for (let i = 0; i < pixels.length; i++) pixels[i] = 605 + ((i + frame) % 46)
    pixels[40] = 410
    if (frame === 5) pixels.fill(500)
    mask.update(view, depth, 'luminance-alpha', frame * 33)
    assert.ok(data().every((value) => value === 0))
  }
})

test('steady foreground covers the lawn, survives a dropout and clears when removed', () => {
  const { view, pixels, depth, mask } = depthFixture()
  const read = () => mask.getDepthInMeters(0.5, 0.5)
  const update = (t) => mask.update(view, depth, 'luminance-alpha', t)
  pixels.fill(550)
  update(0)
  assert.equal(read(), 0)
  update(33)
  assert.ok(Math.abs(read() - 0.55) < 1e-6)
  mask.update(view, null, 'luminance-alpha', 66)
  assert.ok(mask.mesh.visible)
  pixels.fill(0)
  update(99)
  assert.ok(read() > 0)
  update(132)
  assert.equal(read(), 0)
  pixels.fill(550)
  update(165)
  update(198)
  mask.update(view, { isValid: false }, 'luminance-alpha', 290)
  assert.ok(!mask.mesh.visible)
  update(323)
  assert.equal(read(), 0)
})

test('rotated, sloped tabletop is excluded, while a raised patch steers pets and masks grass', () => {
  const { park, view, depth, mask } = depthFixture()
  const camera = new PerspectiveCamera(50, 1, 0.02, 10)
  camera.position.set(0, 0.65, 0.65)
  camera.rotation.x = -Math.PI / 4
  camera.updateMatrixWorld()
  view.transform.matrix = camera.matrixWorld.elements
  const rotate = new Matrix4().makeRotationZ(Math.PI / 2).setPosition(1, 0, 0)
  depth.normDepthBufferFromNormView.matrix = rotate.elements
  const n = 64
  depth.width = depth.height = n
  const pixels = new Float32Array(n * n)
  depth.data = pixels.buffer
  depth.rawValueToMeters = 1
  for (let y = 0; y < n; y++) {
    for (let x = 0; x < n; x++) {
      const lifted = x >= 23 && x < 30 && y >= 33 && y < 41
      const slope = (1 - ((2 * (x + 0.5)) / n - 1) / view.projectionMatrix[5]) * Math.SQRT1_2
      pixels[y * n + x] = (lifted ? 0.54 : 0.65) / slope
    }
  }
  for (const t of [0, 33]) mask.update(view, depth, 'float32', t)
  assert.equal(mask.getDepthInMeters(0.6, 0.4), 0)
  assert.ok(mask.getDepthInMeters(0.6, 0.6) > 0)
  assert.equal(mask.getDepthInMeters(0.4, 0.6), 0)
  const data = mask.mesh.material.uniforms.image.value.image.data
  const weights = data.filter((_, i) => i % 2)
  assert.equal(weights.filter(Boolean).length, 7 * 8 - 4)
  assert.ok(weights.every((w) => !w || w === DataUtils.toHalfFloat(1)))
  const inverse = new Matrix4().makeScale(unit, unit, unit).invert()
  assert.ok(obstaclesFromDepth(view, mask, inverse).length > 0)
  mask.dispose()
  assert.equal(park.children.length, 0)
})

test('occlusion uses each eye’s own depth buffer and releases it on resize or exit', () => {
  const { park, view, depth, mask: left } = depthFixture()
  const right = depthMask(park, 1)
  left.update(view, depth, 'luminance-alpha', 0)
  const { material } = left.mesh
  assert.ok(left.mesh.visible && !right.mesh.visible)
  assert.ok(!left.mesh.layers.test(right.mesh.layers))
  assert.ok(material.depthTest && !material.depthWrite && material.transparent && left.mesh.renderOrder > 0)
  assert.equal(material.blendSrc, ZeroFactor)
  assert.equal(material.blendDst, OneMinusSrcAlphaFactor)
  assert.equal(material.uniforms.image.value.magFilter, LinearFilter)
  const { image } = material.uniforms
  const texture = image.value
  let freed = false
  texture.addEventListener('dispose', () => {
    freed = true
  })
  left.update(view, { ...depth, width: 3, height: 3 }, 'luminance-alpha', 33)
  assert.ok(freed)
  assert.equal(image.value.image.data.length, 18)
  left.dispose()
  right.dispose()
  assert.equal(park.children.length, 0)
})

test('a late response to a stalled AR request cannot take over a retry', async (t) => {
  const { input, play } = setup()
  const modes = []
  const xr = { setReferenceSpaceType() {}, setFramebufferScaleFactor() {} }
  const controller = parkXR({ xr }, {}, new Group(), new Group(), input, play, (mode) => modes.push(mode))
  const attempts = []
  withNavigator(t, {
    xr: { requestSession: (_, options) => new Promise((resolve) => attempts.push({ options, resolve })) },
  })
  let timeout
  t.mock.method(globalThis, 'setTimeout', (callback, ms) => {
    assert.equal(ms, 12000)
    timeout = callback
  })
  const first = controller.start()
  assert.equal(modes.at(-1), 'starting')
  timeout()
  assert.equal(modes.at(-1), 'timeout')
  const second = controller.start(true)
  assert.ok(attempts[0].options.depthSensing)
  assert.deepEqual(attempts[1].options.optionalFeatures, ['dom-overlay'])
  let ended = 0
  const late = {
    async end() {
      ended++
    },
  }
  attempts[0].resolve(late)
  await first
  assert.equal(modes.at(-1), 'starting')
  controller.stop()
  attempts[1].resolve(late)
  await second
  assert.equal(ended, 2)
  assert.equal(modes.at(-1), 'preview')
  assert.ok(!controller.active)
})

test('camera stops video tracks on close and when permission arrives after cancellation', async (t) => {
  let grant
  withNavigator(t, {
    mediaDevices: {
      getUserMedia: (options) => {
        assert.equal(options.audio, false)
        assert.equal(options.video.facingMode.ideal, 'environment')
        return new Promise((resolve) => {
          grant = resolve
        })
      },
    },
  })
  const modes = []
  const video = { async play() {} }
  const camera = parkCamera(video, (mode) => modes.push(mode))
  let stopped = 0
  const track = Object.assign(new EventTarget(), {
    stop() {
      stopped++
    },
  })
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] }
  const first = camera.start()
  camera.stop()
  grant(stream)
  await first
  assert.equal(stopped, 1)
  assert.equal(video.srcObject, null)
  const second = camera.start()
  grant(stream)
  await second
  assert.equal(modes.at(-1), 'camera')
  assert.equal(video.srcObject, stream)
  camera.stop()
  assert.equal(stopped, 2)
  assert.equal(video.srcObject, null)
  assert.equal(modes.at(-1), 'preview')
})

test('a head-on approach curves around the mushroom and returns to the target', () => {
  const { position, play, step } = setup()
  const z = position.z
  const obstacle = { x: 0, z: z + 2.8, radius: 0.6 }
  play.obstacles.push(obstacle)
  play.lure = new Vector3(0, 0, z + 4.8)
  let min = Infinity,
    bend = 0
  for (let i = 0; i < 540; i++) {
    step(1)
    min = Math.min(min, Math.hypot(position.x, position.z - obstacle.z))
    bend = Math.max(bend, Math.abs(position.x))
  }
  assert.ok(min > 1.45, min)
  assert.ok(bend > 1.6, bend)
  assert.ok(position.distanceTo(play.lure) < 0.6, position.toArray().join(','))
})

test('camera finger coordinates are relative to palm size and unproject the capture pose', () => {
  const view = new PerspectiveCamera(50, 0.6, 0.02, 10)
  view.position.set(1, 0.65, 1)
  view.rotation.x = -Math.PI / 2
  view.updateMatrixWorld()
  const toPark = new Matrix4()
    .makeScale(unit, unit, unit)
    .setPosition(1, 0, 1)
    .invert()
    .multiply(view.matrixWorld)
  function sample(size) {
    const points = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.5 }))
    points[0].y += size
    points[4].x -= size * 0.1
    points[8].x += size * 0.1
    return fingerRay(points, view.aspect, view.projectionMatrixInverse, toPark)
  }
  assert.equal(sample(0.01), undefined)
  const { ray, gap } = sample(0.2)
  assert.ok(Math.abs(gap - sample(0.4).gap) < 1e-6)
  assert.ok(gap < 0.29)
  assert.ok(ray.distanceToPoint(new Vector3(0, 0, 0)) < 1e-6)
})

test('camera gestures attract, stroke, pinch, carry, release and recover from loss of the hand', () => {
  const { play, position, animal, step, input } = setup()
  const z = position.z
  const fingers = (x, gap) =>
    input.fingers({ ray: new Ray(new Vector3(x, 10, z), new Vector3(0, -1, 0)), gap })
  assert.equal(fingers(0, 0.8), 'following')
  assert.equal(fingers(0.35, 0.8), 'stroke')
  assert.equal(play.stroked, animal)
  assert.ok(play.affection > 0)
  assert.equal(fingers(0.1, 0.18), 'held')
  assert.equal(play.finger, null)
  for (let i = 0; i < 10; i++) {
    assert.equal(fingers(2, 0.38), 'held')
    step(4)
  }
  assert.ok(position.y > 1.4 && position.x > 1.9)
  fingers(2, 0.6)
  assert.equal(play.held, null)
  step(40)
  assert.equal(position.y, 0)
  assert.equal(play.affection, 0)
  assert.equal(fingers(-4, 0.1), 'miss')
  assert.equal(fingers(2, 0.1), 'miss')
  fingers(2, 0.7)
  assert.equal(fingers(2, 0.1), 'held')
  input.hand()
  assert.equal(play.held, null)
  fingers(-2, 0.7)
  step(180)
  assert.ok(position.x < 1)
  input.reset()
  assert.ok(!play.finger && !play.held && !play.stroked)
})

test('hand silhouette leads smooth motion without extrapolating jitter, jumps or stale samples', () => {
  const pose = (x) => Array.from({ length: 21 }, () => ({ x, y: 0.5 }))
  const current = pose(0.5)
  for (const old of [undefined, pose(0.499), pose(0.03)]) {
    assert.equal(predictHand(current, old, 0.5, 35, 30), current)
  }
  assert.equal(predictHand(current, pose(0.45), 0.5, 180, 30), current)
  const moved = predictHand(current, pose(0.46), 0.5, 35, 35)
  assert.ok(moved[8].x > 0.52 && moved[8].x < 0.54)
  assert.equal(moved[8].y, 0.5)
  assert.equal(current[8].x, 0.5)
})

test('hand colour follows the current hand, rejecting a joint over the table and out-of-frame points', () => {
  const rgba = new Uint8Array(4 * 5 * 3)
  const points = Array.from({ length: 21 }, () => ({ x: 0.5, y: 0.95 }))
  const joints = [1, 5, 9, 13, 17]
  for (const [x, joint] of joints.entries()) {
    points[joint] = { x: (x + 0.5) / 5, y: 0.05 }
    rgba.set([80, 60, 53, 255], x * 4)
    rgba.set([103, 97, 88, 255], (x + 5) * 4)
  }
  rgba.set([235, 230, 215, 255])
  points[5].x = -0.02
  assert.deepEqual(
    handColour(points, rgba, 5, 3, 0),
    [80, 60, 53].map((c) => c / 255),
  )
  assert.deepEqual(
    handColour(points, rgba, 5, 3, 0.52),
    [103, 97, 88].map((c) => c / 255),
  )
  points[9].x = points[13].x = 1.1
  assert.equal(handColour(points, rgba, 5, 3, 0), null)
})

test('camera hand region wins over coarse depth and clears even on a missed depth frame', () => {
  const { mask, depth, view } = depthFixture()
  const region = {}
  const uniforms = mask.mesh.material.uniforms
  mask.update(view, depth, 'luminance-alpha', 0, region)
  assert.equal(uniforms.handRegion.value, region)
  assert.ok(uniforms.hasHand.value)
  mask.update(view, null, 'luminance-alpha', 33)
  assert.ok(mask.mesh.visible)
  assert.equal(uniforms.handRegion.value, null)
  assert.equal(uniforms.hasHand.value, false)
  mask.dispose()
})

test('hand edges exclude dark carpet and disconnected patches even when the colour matches', () => {
  const width = 25,
    height = 13
  const area = new Uint8ClampedArray(width * height * 4)
  const frame = new Uint8Array(area.length)
  const palm = [226, 186, 168]
  const index = (x, y) => 4 * (y * width + x)
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = index(x, y)
      const seed = x === 4 && y === 6
      const finger = x > 1 && x < 11 && y >= 4 && y < 9
      const patch = x > 13 && x < 19
      area.set([255, x < 22 ? 255 : 0, seed ? 255 : 0, 255], i)
      frame.set(finger || patch ? palm : [112, 90, 77], i)
    }
  }
  frame.set([92, 76, 72], index(7, 6))
  refineHand(
    area,
    frame,
    width,
    height,
    palm.map((c) => c / 255),
    new Uint32Array(width * height),
  )
  for (const [x, y] of [
    [4, 6],
    [9, 5],
    [7, 6],
  ])
    assert.equal(area[index(x, y) + 1], 255)
  for (const [x, y] of [
    [4, 2],
    [11, 7],
    [15, 5],
    [22, 4],
  ]) {
    assert.equal(area[index(x, y) + 1], 0)
    assert.equal(area[index(x, y) + 3], 255)
  }
  assert.ok(area.every((value, i) => i % 4 !== 1 || value === 0 || value === 255))
})
