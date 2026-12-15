import { test } from 'node:test'
import assert from 'node:assert/strict'
import { DoubleSide, Mesh, SphereGeometry, Vector3 } from 'three'
import { addSuds, dirt, furMaterial } from '../src/pets/fur.js'
import { coatCoverage, nextView } from '../src/pets/coverage.js'
import { eyelids } from '../src/pets/expression.js'

function coat() {
  const mesh = new SphereGeometry(1, 64, 32)
  mesh.translate(0, 1, 0)
  return dirt('body', true, mesh)
}

const front = new Vector3(0, 1, 1)
const back = new Vector3(0, 1, -1)

test('a wipe requires foam, is local and scores only once', () => {
  const mask = coat()
  const original = mask.texture.image.data.slice()
  assert.equal(mask.stroke(front, 0.3, 'brush'), 0)
  assert.equal(mask.stroke(front, 0.32, 'sponge'), 0)
  mask.lather()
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

test('foam stays until the sponge passes, and the final rinse clears residue', () => {
  const mask = coat()
  const data = mask.texture.image.data
  const channel = (offset) => data.some((byte, i) => i % 4 === offset && byte > 0)
  const before = data.slice()
  assert.ok(mask.stroke(front, 0.41, 'foam') > 0)
  assert.ok(channel(1))
  for (let i = 0; i < 120; i++) mask.fade(1 / 60)
  assert.ok(channel(1) && channel(0))
  assert.ok(data.every((v, i) => i % 4 === 1 || v === before[i]))
  assert.equal(mask.stroke(front, 0.28, 'brush'), 0)
  assert.equal(mask.stroke(front, 0.41, 'foam'), 0)
  mask.rinse()
  for (let i = 0; i < 120; i++) mask.fade(1 / 60)
  assert.ok(!channel(0) && !channel(1))
})

test('brushing rewards new surface and preserves combed fur when switching tools', () => {
  const mask = coat()
  mask.lather()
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
  mask.lather()
  mask.stroke(front, 0.41, 'sponge')
  assert.ok(mask.stroke(front, 0.28, 'brush') > 0)
})

test('the final wash wets the remaining dirt but leaves brushed patches dry', () => {
  const mask = coat()
  const data = mask.texture.image.data
  mask.lather()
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
test('a remaining patch blocks completion of each stage even with a mostly clean coat', () => {
  const mesh = new Mesh(new SphereGeometry(1, 96, 64))
  mesh.position.y = 1.1
  const mask = dirt('body', true, mesh.geometry)
  mesh.userData.mask = mask
  const check = coatCoverage([mesh])
  const p = new Vector3(0, 0, 1)
  mask.stroke(p, 2.25, 'foam')
  assert.ok(check('foam').ratio > 0.76)
  assert.ok(!check('foam').complete)
  assert.equal(check('sponge').ratio, 0)
  mask.stroke(new Vector3(0, 0, -1), 1.5, 'foam')
  assert.ok(check('foam').complete)
  mask.lather()
  mask.stroke(p, 2.25, 'sponge')
  assert.ok(check('sponge').ratio > 0.76)
  assert.ok(!check('sponge').complete)
  assert.ok(Math.cos(check('sponge').view.angle) < 0)
  mask.stroke(new Vector3(0, 0, -1), 1.5, 'sponge')
  assert.ok(check('sponge').complete)
  mask.stroke(p, 2.55, 'brush')
  assert.ok(check('brush').ratio > 0.76)
  assert.ok(!check('brush').complete)
  mask.stroke(new Vector3(0, 0, -1), 1.6, 'brush')
  assert.ok(check('brush').complete)
  mask.reset(true)
  assert.equal(check('sponge').ratio, 0)
  assert.equal(check('brush').ratio, 0)
})

test('a damp muzzle counts towards brushing even when no washing is needed there', () => {
  const mesh = new Mesh(new SphereGeometry(1, 64, 32))
  mesh.position.y = 1.1
  const mask = dirt('head', true, mesh.geometry)
  mesh.userData.mask = mask
  const check = coatCoverage([mesh])
  assert.equal(check('brush').ratio, 0)
  mask.stroke(new Vector3(0, 0, 1), 0.4, 'brush')
  assert.ok(mask.brushedSurface)
  assert.ok(check('brush').ratio > 0)
})

test('cat and dog fully close and reopen their eyes even at 15 fps', () => {
  for (const kind of [1, 2]) {
    const samples = Array.from({ length: 15 * 15 }, (_, i) => eyelids(i / 15, kind))
    assert.ok(samples.every((value) => value >= 0 && value <= 1))
    assert.ok(samples.filter((v, i) => v === 1 && samples[i - 1] < 1).length >= 4)
    assert.ok(samples.filter((v) => v === 0).length > samples.length * 0.65)
  }
})

test('repeated turns expose both sides of a persistent patch without a full spin', () => {
  const view = { angle: 0, pitch: 0.86 }
  const front = nextView(view, Math.PI * 2 - 0.7, 0.22, 1)
  assert.equal(front.angle, Math.PI * 2)
  const right = nextView(view, front.angle, front.pitch, front.side)
  const back = nextView(view, right.angle, right.pitch, right.side)
  const left = nextView(view, back.angle, back.pitch, back.side)
  assert.ok(right.angle > front.angle && left.angle < front.angle)
  assert.ok(right.pitch < front.pitch && left.pitch < front.pitch)
})

test('bubble centres stay attached to the coat and share its wash mask', () => {
  const geometry = new SphereGeometry(1, 64, 32)
  const mask = dirt('body', true, geometry)
  const skin = new Mesh(geometry, furMaterial({ kind: 1, coat: 0 }, 'body', mask))
  const layer = addSuds(skin)
  assert.equal(layer.parent, skin)
  assert.equal(layer.material.side, DoubleSide)
  assert.equal(layer.material.uniforms.dirt.value, mask.texture)
  const anchors = layer.geometry.attributes.anchor
  assert.ok(anchors.count > 1000)
  assert.equal(anchors.count, layer.geometry.instanceCount)
  for (let i = 0; i < anchors.count; i++) {
    const point = new Vector3().fromBufferAttribute(anchors, i)
    assert.ok(Math.abs(point.length() - 1) < 0.01)
    assert.ok(layer.geometry.boundingSphere.containsPoint(point))
    assert.ok(anchors.getW(i) > 0 && anchors.getW(i) < 0.1)
  }
})
