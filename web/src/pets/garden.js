import * as T from 'three'
import { ballMotion } from './ball.js'

// Work in projected ground coordinates so two animals never aim for the
// same patch of screen, including on wide displays.
export const tilt = 0.54
const clamp = T.MathUtils.clamp
const vec = (x = 0, y = 0) => new T.Vector2(x, y)
const damp = (dt, rate) => 1 - Math.exp(-dt * rate)
const yaw = (a, b) => Math.atan2(Math.sin(b - a), Math.cos(b - a))
// Steer along the tangents of the obstacles ahead. A cluster of depth samples
// contributes one blocked angular interval, not a series of separate turns.
function detour(a, obstacles, force, scale) {
  const x = a.at.x,
    z = a.at.y / tilt
  const fx = force.x,
    fz = force.y / tilt
  const speed = Math.hypot(fx, fz)
  const target = Math.hypot(a.goal.x - x, a.goal.y / tilt - z)
  let left = 0,
    right = 0,
    pushX = 0,
    pushZ = 0
  for (const obstacle of obstacles) {
    const dx = obstacle.x - x,
      dz = obstacle.z - z
    const radius = obstacle.radius + scale * 1.8
    const distance = Math.hypot(dx, dz)
    if (distance < radius) {
      const strength = (8 * (radius - distance)) / Math.max(distance, 0.001)
      pushX -= distance ? dx * strength : -8 * radius
      pushZ -= dz * strength
    }
    if (!speed || distance > radius + 3 * scale || distance > target + radius) continue
    const along = (dx * fx + dz * fz) / speed
    const across = (dx * fz - dz * fx) / speed
    const clearance = radius + 0.27 * scale
    if (along <= 0 || Math.abs(across) >= clearance || along > target) continue
    const center = Math.atan2(across, along)
    const arc = Math.asin(Math.min(1, clearance / distance))
    const weight = 1 - T.MathUtils.smoothstep(distance - radius, 1.2 * scale, 3 * scale)
    left = Math.min(left, (center - arc) * weight)
    right = Math.max(right, (center + arc) * weight)
  }
  // Prefer the same side as the previous frame when two routes are similar.
  if (!left && !right) a.side = 0
  else if (!a.side || (a.side > 0 ? right + left : -left - right) > 0.65) a.side = right < -left ? 1 : -1
  const turn = a.side > 0 ? right : left
  const sin = Math.sin(turn),
    cos = Math.cos(turn)
  force.set(fx * cos + fz * sin + pushX, (fz * cos - fx * sin + pushZ) * tilt)
}

export function garden(animals, ball, park) {
  const count = animals.length
  const runners = animals.map((a, i) => ({
    pet: a,
    i,
    at: vec(),
    home: vec(),
    speed: 0,
    airborne: false,
    turn: 0,
    walking: false,
    goal: vec(),
    phase: i * 2.39,
    pace: 1 + 0.16 * Math.cos(i * 17),
    rank: -1,
  }))
  const motion = ballMotion(ball)
  const destination = vec(),
    aim = vec(),
    force = vec(),
    delta = vec(),
    wander = vec()
  let W,
    H,
    scale,
    age = 10,
    elapsed = 0,
    flight = 1
  function resize(w, h) {
    if (W === w && H === h) return
    W = w
    H = h
    const columns = Math.min(
      count,
      Math.max(Math.ceil(count / 3), Math.round(Math.sqrt((count * W) / (0.48 * H)))),
    )
    const rows = Math.ceil(count / columns)
    scale = Math.min(0.787, W / (columns * 3.93), (H * 0.456) / (rows * 3.11), W / (7.65 + 0.65 * count))
    for (const a of runners) {
      const row = Math.floor(a.i / columns),
        size = Math.min(columns, count - row * columns)
      a.home.set(
        W * 0.838 * (((a.i % columns) + 0.5) / size - 0.5),
        H * (0.477 + (0.366 * (row + 0.5)) / rows - 0.634),
      )
      a.at.copy(a.home)
      a.speed = a.turn = 0
      a.walking = false
      a.pet.root.scale.setScalar(scale)
      a.pet.root.rotation.y = -a.at.x * (park ? 0.16 : 0.28)
      a.rank = -1
    }
    motion.resize(scale, W, H / tilt)
    age = 10
  }
  function toss(x, y) {
    aim.set(ball.position.x, ball.position.z * tilt)
    destination.set(W * (clamp(x, 0.092, 0.908) - 0.5), H * (clamp(y, 0.464, 0.832) - 0.634))
    flight = 0.48 + Math.min(0.38, aim.distanceTo(destination) * 0.089)
    motion.toss(destination.x, destination.y / tilt, flight)
    age = 0
    const order = [...runners].sort(
      (a, b) => a.at.distanceToSquared(destination) - b.at.distanceToSquared(destination),
    )
    // A pet between the camera and a throw near the fence hides the ball.
    // Approach from the sides when there is no space behind it.
    const side = destination.x > 0 ? -1 : 1
    const fence = destination.y < H * -0.218 + scale * 2.67
    const across = Math.abs(destination.x) + 3.48 * scale < W * 0.49
    const offsets = fence
      ? [
          [1.94, 0],
          [across ? -1.94 : 1.94, across ? 0 : 3.3],
          [0, 3.43],
        ]
      : [
          [0, -1.44],
          [3.15, -1.24],
          [across ? -3.15 : 3.15, across ? -1.24 : 2.35],
        ]
    // Assign the nearest available runner to each spot once per throw.
    // Swapping targets mid-run makes the animals cross paths and jitter.
    for (const a of runners) a.rank = -1
    const available = order.slice(0, Math.min(3, Math.ceil(count / 2)))
    for (const [rank, [dx, dy]] of offsets.entries()) {
      if (!available.length) break
      const spot = destination.clone().add(vec(side * dx * scale, dy * scale))
      spot.x = clamp(spot.x, -W * 0.49 + 1.48 * scale, W * 0.49 - 1.48 * scale)
      spot.y = clamp(spot.y, H * -0.218 + scale * 1.45, H * 0.232 - scale * 0.74)
      available.sort((a, b) => a.at.distanceToSquared(spot) - b.at.distanceToSquared(spot))
      const runner = available.shift()
      runner.rank = rank
      runner.offset = spot.sub(destination)
    }
  }
  function update(dt) {
    // Limit integration steps without slowing motion on 30 Hz displays.
    const steps = Math.max(1, Math.ceil(dt * 120))
    for (let i = 0; i < steps; i++) advance(dt / steps)
  }
  function advance(dt) {
    elapsed += dt
    if (park?.affection > 0) park.affection = Math.max(0, park.affection - dt)
    age += dt
    motion.step(dt)
    aim.set(ball.position.x, ball.position.z * tilt)
    if (age < flight) aim.lerp(destination, 1 - T.MathUtils.smoothstep(age / flight, 0.48, 1))
    for (const a of runners) {
      const t = elapsed * a.pace,
        phase = a.i * 2.39
      const root = a.pet.root
      const grip = park?.held
      const held = grip?.animal === a.pet
      if (held || a.airborne) {
        const point = held ? grip.point : root.position
        const edge = W * 0.49 - 2.2 * scale
        a.at.x = clamp(point.x, -edge, edge)
        a.at.y = clamp(point.z * tilt, -H * 0.218 + scale * 1.45, H * 0.232 - scale * 2.2 * tilt)
        const y = held
          ? T.MathUtils.lerp(root.position.y, point.y, damp(dt, 16))
          : Math.max(0, root.position.y - dt * 5)
        root.position.set(a.at.x, y, a.at.y / tilt)
        a.airborne = held || y > 0
        a.walking = false
        a.speed = a.turn = 0
        a.rank = -1
        a.home.copy(a.at)
        a.pet.animate(t + phase, 0.48, 0, 0, 0, dt)
        continue
      }
      const chasing = a.rank >= 0 && age < 5.4 && age > 0.12 * a.rank

      // Stagger the short walks. Hold one destination long enough for a
      // pet to arrive, look around and rest before the next excursion.
      const excursion = park ? Math.floor((t + (phase % 3)) / 3.8) : Math.floor((t + (phase % 5)) / 6.7)
      const direction = excursion * 2.39 + phase
      const range =
        excursion === 0
          ? 0
          : scale * (park ? Math.min(3.2, 6.3 / Math.sqrt(count)) : Math.min(1.63, 3.8 / Math.sqrt(count)))
      wander.set(Math.sin(direction) * range, Math.cos(direction) * range * tilt)
      a.goal.copy(a.home).add(wander)
      const lure = park?.lure ?? park?.finger
      if (lure) {
        a.goal.set(lure.x, lure.z * tilt)
      } else if (chasing) {
        // One pet can reach and nudge the ball. The others flank it.
        delta.copy(aim)
        if (a.rank > 0) delta.add(a.offset)
        a.goal.lerp(delta, clamp((5.4 - age) * 1.13, 0, 1))
      }
      a.goal.x = clamp(a.goal.x, -W * 0.49 + 1.68 * scale, W * 0.49 - 1.68 * scale)
      a.goal.y = clamp(a.goal.y, -H * 0.218 + scale * 1.6, H * 0.232 - scale * 0.89)
      force
        .copy(a.goal)
        .sub(a.at)
        .multiplyScalar(chasing ? 2.16 : 1.04)
      const space = scale * (chasing ? 2.67 : 3.15)
      for (const b of runners) {
        if (a === b || b.airborne) continue
        delta.copy(a.at).sub(b.at)
        const distance = delta.length()
        if (distance < space)
          force.addScaledVector(delta, (4.4 * (space - distance)) / Math.max(0.001, distance))
      }
      if (park?.obstacles.length) detour(a, park.obstacles, force, scale)
      else a.side = 0
      // Steering is calculated on the ground, not the foreshortened
      // screen. A pet can brake and pivot, but never translate sideways.
      // Leave a ball diameter between the longest pet and the fence.
      const limit = W * 0.49 - 2.2 * scale
      const low = H * -0.218 + scale * 1.45,
        high = H * 0.232 - scale * 2.2 * tilt
      // Project avoidance along fences instead of aiming through them.
      force.x = clamp(force.x, (-limit - a.at.x) * 3, (limit - a.at.x) * 3)
      force.y = clamp(force.y, (low - a.at.y) * 3, (high - a.at.y) * 3)
      force.y /= tilt
      const demand = force.length() / scale
      // Near a crowded destination small changes in separation can
      // reverse the steering force. Rest and watch the ball instead.
      const distance = a.goal.distanceTo(a.at) / scale
      const arrived = distance < (a.walking ? (chasing ? 0.59 : 0.33) : 0.8) && demand < 2.6
      a.walking = !arrived && demand > (a.walking ? 0.33 : 0.94)
      const bearing = Math.atan2(force.x, force.y)
      const look = lure
        ? Math.atan2(lure.x - a.at.x, lure.z - a.at.y / tilt)
        : chasing
          ? Math.atan2(aim.x - a.at.x, (aim.y - a.at.y) / tilt)
          : -a.at.x * (park ? 0.12 : 0.18)
      const heading = a.walking ? bearing : look
      let error = yaw(root.rotation.y, heading)
      if (Math.abs(error) > 2.94 && a.turn * error < 0) error -= Math.sign(error) * 2 * Math.PI
      const rate = chasing ? 3.25 : a.walking ? 2.16 : 1.35
      const targetTurn = clamp(error * (chasing ? 4.6 : 2.9), -rate, rate)
      a.turn += (targetTurn - a.turn) * damp(dt, 12)
      root.rotation.y += a.turn * dt
      const dx = Math.sin(root.rotation.y),
        dz = Math.cos(root.rotation.y)
      const alignment = Math.max(0, Math.cos(root.rotation.y - bearing))
      const cruise = Math.min(demand, (chasing ? 4.1 : 1.57) * a.pace)
      const freeX = dx ? (Math.sign(dx) * limit - a.at.x) / dx : Infinity
      const freeZ = dz ? ((dz > 0 ? high : low) - a.at.y) / (dz * tilt) : Infinity
      const available = Math.max(0, Math.min(freeX, freeZ)) / scale
      const desired = a.walking ? Math.min(cruise * alignment ** 3, available * 3.4) : 0
      a.speed += (desired - a.speed) * damp(dt, desired > a.speed ? 5 : 12)
      const travel = Math.max(0, Math.min(dt * scale * a.speed, freeX, freeZ))
      a.at.x += dx * travel
      a.at.y += dz * travel * tilt
      root.position.set(a.at.x, 0, a.at.y / tilt)
      const speed = dt ? travel / (scale * dt) : a.speed
      const cadence = 4.8 + speed * 2.35
      const stride = Math.min(1, speed / (cadence * 0.17))
      a.phase += dt * cadence
      a.pet.animate(
        t + phase,
        park?.stroked === a.pet && park.affection > 0 ? 1 : lure && distance < 1.8 ? 0.7 : 0,
        0,
        Math.sin(a.phase) * stride,
        0,
        dt,
        Math.cos(a.phase) * stride,
        a.turn,
      )
    }
    motion.contacts(runners, scale)
  }
  return { resize, toss, update }
}
