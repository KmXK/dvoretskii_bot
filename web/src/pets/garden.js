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
    velocity: vec(),
    goal: vec(),
    phase: i * 2.39,
    pace: 1 + 0.16 * Math.cos(i * 17),
    rank: -1,
  }))
  const destination = vec(),
    origin = vec()
  let W,
    H,
    scale,
    age = 10,
    elapsed = 0,
    flight = 1,
    startHeight = 0,
    rolling = 0
  function resize(w, h) {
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
      a.velocity.set(0, 0)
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
    elapsed += dt
    age += dt
    const k = Math.min(1, age / flight),
      bounce = Math.max(0, age - flight)
    const blend = 1 - (1 - k) ** 1.43
    const here = origin.clone().lerp(destination, blend)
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

      a.goal
        .copy(a.home)
        .add(
          vec(
            Math.sin(t * 0.56 + phase) * Math.min(scale * 1.12, W * 0.21),
            Math.cos(t * 0.36 + phase) * Math.min(scale * 0.61, H * 0.096),
          ),
        )
      if (chasing) {
        a.goal.lerp(a.approach, clamp((5.4 - age) * 1.13, 0, 1))
      }
      const force = a.goal
        .clone()
        .sub(a.at)
        .multiplyScalar(chasing ? 2.16 : 1.04)
      for (const b of runners) {
        if (a === b) continue
        const delta = a.at.clone().sub(b.at)
        const distance = delta.length()
        if (distance < scale * 3.15)
          force.addScaledVector(delta, (4.4 * (scale * 3.15 - distance)) / Math.max(0.001, distance))
      }
      force.clampLength(0, scale * (chasing ? 4.1 : 1.57) * a.pace)
      a.velocity.lerp(force, damp(dt, 4.7))
      const speed = a.velocity.length() / scale
      a.at.addScaledVector(a.velocity, dt)
      a.at.x = clamp(a.at.x, -W * 0.49 + 1.48 * scale, W * 0.49 - 1.48 * scale)
      a.at.y = clamp(a.at.y, H * -0.218 + scale * 1.45, H * 0.232 - scale * 0.74)
      const root = a.pet.root
      root.position.set(a.at.x, 0, a.at.y / tilt)
      const facing = chasing
        ? Math.atan2(destination.x - a.at.x, (destination.y - a.at.y) / tilt)
        : clamp((a.velocity.x / scale) * 1.73 - 0.088 * a.at.x, -1.34, 1.34)
      root.rotation.y += clamp(yaw(root.rotation.y, facing) * damp(dt, 4), -dt * 3.25, dt * 3.25)
      // Swing and lift are a quarter-cycle apart so each paw can plant
      // before pushing off. Travel controls the cadence and stride length.
      const stride = Math.min(1, speed * 1.25)
      a.phase += dt * (3.4 + speed * 2.61)
      a.pet.animate(t + phase, 0, 0, Math.sin(a.phase) * stride, 0, dt, Math.cos(a.phase) * stride)
    }
  }
  return { resize, toss, update }
}
