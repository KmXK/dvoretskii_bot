import { Matrix4, Plane, Ray, Vector3 } from 'three'
import { unit, edgeX, edgeZ } from './parkModel.js'

// WebXR reports distance along the camera's -Z axis, not length along the ray.
// Reject the table itself and sparse returns before steering around nearby objects.
export function obstaclesFromDepth(view, depth, inversePark) {
  const projection = new Matrix4().fromArray(view.projectionMatrix).invert()
  const toPark = new Matrix4().fromArray(view.transform.matrix).premultiply(inversePark)
  const point = new Vector3()
  const cells = new Map()
  for (let i = 0; i < 36; i++) {
    for (let j = 0; j < 36; j++) {
      const u = (i + 0.5) / 36,
        v = (j + 0.5) / 36
      const d = depth.getDepthInMeters(u, v)
      if (!(d > 0)) continue
      point.set(u * 2 - 1, 1 - 2 * v, 0).applyMatrix4(projection)
      point.multiplyScalar(-d / point.z).applyMatrix4(toPark)
      const { x, y, z } = point
      if (Math.abs(x) > edgeX || Math.abs(z) > edgeZ || y * unit < 0.035 || y * unit > 0.19) continue
      const key = Math.floor(x) * (2 * Math.ceil(edgeZ)) + Math.floor(z)
      const cell = cells.get(key) ?? { x: 0, z: 0, count: 0, radius: 0.74 }
      cell.x += (x - cell.x) / ++cell.count
      cell.z += (z - cell.z) / cell.count
      cells.set(key, cell)
    }
  }
  return [...cells.values()].filter((cell) => cell.count >= 2)
}

export function parkInput(animals, play) {
  const floor = new Plane(new Vector3(0, 1, 0))
  const ray = new Ray()
  const touches = new Map()
  const center = new Vector3()
  let tap,
    previous,
    pinching = false

  function nearest(distance) {
    let candidate
    let best = Infinity
    for (const animal of animals) {
      const { position, scale } = animal.root
      center.copy(position)
      center.y += scale.x * 1.3
      const d = distance(center) / scale.x
      if (d < 1.85 && d < best) {
        best = d
        candidate = animal
      }
    }
    return candidate
  }

  function lift(animal, point, hand) {
    play.held = { animal, point: point.clone(), hand }
    play.lure = null
  }

  // A pair of touchscreen contacts translates the pet parallel to the table.
  // Keep the grab offset so the model never snaps to the midpoint.
  function touch(id, localRay, x, y, down, mouse = false) {
    if (play.held?.hand) return
    if (down) {
      tap = touches.size ? null : { x, y }
      touches.set(id, localRay)
    }
    if (!touches.has(id)) return
    touches.set(id, localRay)
    if (tap && Math.hypot(x - tap.x, y - tap.y) > 8) tap = null
    if (touches.size !== (mouse ? 1 : 2)) return
    const [a, b = a] = touches.values()
    ray.origin.copy(a.origin).lerp(b.origin, 0.5)
    ray.direction.copy(a.direction).lerp(b.direction, 0.5).normalize()
    const hit = ray.intersectPlane(floor, new Vector3())
    if (!hit) return
    if (!play.held) {
      if (mouse && !down) return
      const animal = nearest((p) => ray.distanceToPoint(p))
      if (!animal) return
      tap = null
      lift(animal, animal.root.position, false)
      play.held.point.y = 1.55
    } else if (previous) {
      play.held.point.add(hit.clone().sub(previous))
    }
    previous = hit
  }
  function release(id, cancelled) {
    if (!touches.has(id)) return
    const hit = tap && !cancelled && touches.get(id).intersectPlane(floor, new Vector3())
    touches.delete(id)
    previous = tap = null
    if (!play.held?.hand) play.held = null
    if (hit) return hit
  }

  // Hysteresis prevents hand-tracking jitter from repeatedly dropping a pet.
  function hand(thumb, index) {
    if (touches.size) return
    if (!thumb || !index) {
      if (play.held?.hand) play.held = null
      pinching = false
      return
    }
    const distance = thumb.distanceTo(index) * unit
    const point = thumb.clone().lerp(index, 0.5)
    if (distance > 0.04) {
      pinching = false
      play.held = null
      return
    }
    if (!pinching && distance < 0.024) {
      pinching = true
      const animal = nearest((p) => point.distanceTo(p))
      if (animal) lift(animal, point, true)
    }
    if (play.held?.hand) {
      play.held.point.copy(point)
      play.held.point.y = Math.max(0, Math.min(7, point.y - 1.3 * play.held.animal.root.scale.x))
    }
  }
  function reset() {
    touches.clear()
    previous = tap = play.held = null
    pinching = false
  }
  return { touch, release, hand, reset }
}
