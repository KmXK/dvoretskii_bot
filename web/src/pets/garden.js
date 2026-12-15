import * as T from 'three'

// Work in projected ground coordinates so two animals never aim for the
// same patch of screen, including on wide displays.
export const tilt = 0.54
const clamp = T.MathUtils.clamp
const vec = (x = 0, y = 0) => new T.Vector2(x, y)
const damp = (dt, rate) => 1 - Math.exp(-dt * rate)
const yaw = (a, b) => Math.atan2(Math.sin(b - a), Math.cos(b - a))
export function garden(animals, ball) {
  const count = animals.length
  const runners = animals.map((a, i) => ({
    pet: a,
    i,
    at: vec(),
    home: vec(),
    speed: 0,
    turn: 0,
    walking: false,
    goal: vec(),
    phase: i * 2.39,
    pace: 1 + 0.16 * Math.cos(i * 17),
    rank: -1,
  }))
  const destination = vec(),
    origin = vec(),
    here = vec(),
    force = vec(),
    delta = vec(),
    wander = vec()
  let W,
    H,
    scale,
    age = 10,
    elapsed = 0,
    flight = 1,
    startHeight = 0,
    rolling = 0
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
      a.pet.root.rotation.y = -a.at.x * 0.28
      a.rank = -1
    }
    destination.set(W * 0.235, H * 0.137)
    origin.copy(destination)
    ball.scale.setScalar(Math.min(0.96, scale * 1.35))
    age = 10
  }
  function toss(x, y) {
    origin.set(ball.position.x, ball.position.z * tilt)
    destination.set(W * (clamp(x, 0.092, 0.908) - 0.5), H * (clamp(y, 0.464, 0.832) - 0.634))
    flight = 0.48 + Math.min(0.38, origin.distanceTo(destination) * 0.089)
    startHeight = ball.position.y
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
      runner.approach = spot
    }
  }
  function update(dt) {
    // Limit integration steps without slowing motion on 30 Hz displays.
    const steps = Math.max(1, Math.ceil(dt * 120))
    for (let i = 0; i < steps; i++) advance(dt / steps)
  }
  function advance(dt) {
    elapsed += dt
    age += dt
    const k = Math.min(1, age / flight),
      bounce = Math.max(0, age - flight)
    const blend = 1 - (1 - k) ** 1.43
    here.copy(origin).lerp(destination, blend)
    const height = ball.scale.y * 0.268
    ball.position.set(
      here.x,
      T.MathUtils.lerp(startHeight, height, k) +
        4 * k * (1 - k) * Math.max(0, H * 0.083 - (startHeight - height) * 0.5) +
        Math.abs(Math.sin(bounce * 10)) * Math.exp(-bounce * 6) * 0.52,
      here.y / tilt,
    )
    rolling += dt * 8 * Math.exp(-age * 2.6)
    ball.children[2].rotation.z = rolling
    ball.children[0].position.y = (0.04 - ball.position.y) / ball.scale.y
    for (const a of runners) {
      const t = elapsed * a.pace,
        phase = a.i * 2.39
      const chasing = a.rank >= 0 && age < 5.4 && age > 0.12 * a.rank

      // Stagger the short walks. Hold one destination long enough for a
      // pet to arrive, look around and rest before the next excursion.
      const excursion = Math.floor((t + (phase % 5)) / 6.7)
      const direction = excursion * 2.39 + phase
      const range = excursion === 0 ? 0 : scale * Math.min(1.63, 3.8 / Math.sqrt(count))
      wander.set(Math.sin(direction) * range, Math.cos(direction) * range * tilt)
      a.goal.copy(a.home).add(wander)
      if (chasing) {
        a.goal.lerp(a.approach, clamp((5.4 - age) * 1.13, 0, 1))
      }
      a.goal.x = clamp(a.goal.x, -W * 0.49 + 1.68 * scale, W * 0.49 - 1.68 * scale)
      a.goal.y = clamp(a.goal.y, -H * 0.218 + scale * 1.6, H * 0.232 - scale * 0.89)
      force
        .copy(a.goal)
        .sub(a.at)
        .multiplyScalar(chasing ? 2.16 : 1.04)
      const space = scale * (chasing ? 2.67 : 3.15)
      for (const b of runners) {
        if (a === b) continue
        delta.copy(a.at).sub(b.at)
        const distance = delta.length()
        if (distance < space)
          force.addScaledVector(delta, (4.4 * (space - distance)) / Math.max(0.001, distance))
      }
      // Steering is calculated on the ground, not the foreshortened
      // screen. A pet can brake and pivot, but never translate sideways.
      const root = a.pet.root
      const limit = W * 0.49 - 1.48 * scale
      const low = H * -0.218 + scale * 1.45,
        high = H * 0.232 - scale * 0.74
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
      const look = chasing
        ? Math.atan2(destination.x - a.at.x, (destination.y - a.at.y) / tilt)
        : -a.at.x * 0.18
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
      a.pet.animate(t + phase, 0, 0, Math.sin(a.phase) * stride, 0, dt, Math.cos(a.phase) * stride, a.turn)
    }
  }
  return { resize, toss, update }
}
