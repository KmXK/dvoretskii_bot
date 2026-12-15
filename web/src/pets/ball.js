import { MathUtils, Vector3 } from 'three'

// Simulate in world space. Only the steering code uses the projected lawn.
export function ballMotion(ball) {
  const [shadow, shell] = ball.children
  const p = ball.position
  const velocity = new Vector3()
  const normal = new Vector3()
  const axis = new Vector3()
  const gravity = 22
  let radius, left, right, back, front

  function resize(scale, width, depth) {
    ball.scale.setScalar(Math.min(0.96, scale * 1.35))
    radius = ball.scale.y * 0.268
    right = width * 0.49 - radius
    left = -right
    back = -depth * 0.218 + radius
    front = depth * 0.232 - radius
    p.set(width * 0.235, radius, depth * 0.137)
    velocity.set(0, 0, 0)
  }

  function toss(x, z, time) {
    velocity.set((x - p.x) / time, (radius - p.y) / time + (gravity * time) / 2, (z - p.z) / time)
  }

  function step(dt) {
    if (!dt) return
    const grounded = p.y <= radius && velocity.y === 0
    if (grounded) {
      const speed = velocity.length()
      if (speed) velocity.multiplyScalar(Math.max(0, 1 - dt * (1.9 + 1.35 / speed)))
    } else {
      p.y += velocity.y * dt - (gravity * dt * dt) / 2
      velocity.y -= gravity * dt
      if (p.y <= radius) {
        p.y = radius
        velocity.y = velocity.y < -0.78 ? -velocity.y * 0.42 : 0
        velocity.x *= 0.57
        velocity.z *= 0.57
      }
    }
    p.x += velocity.x * dt
    p.z += velocity.z * dt
    axis.set(velocity.z, 0, -velocity.x)
    const speed = axis.length()
    if (speed > 0) shell.rotateOnWorldAxis(axis.divideScalar(speed), (dt * speed) / radius)
  }

  // Closest point on a horizontal capsule. The low capsule fills the space
  // between the paws; the upper spheres allow a high throw to clear the pet.
  function collide(a, scale, dx, dz, lo, hi, y, r) {
    const root = a.pet.root.position
    const along = MathUtils.clamp((p.x - root.x) * dx + (p.z - root.z) * dz, lo * scale, hi * scale)
    normal.set(p.x - root.x - dx * along, p.y - y * scale, p.z - root.z - dz * along)
    const distance = normal.length()
    const reach = radius + r * scale
    if (distance >= reach) return
    if (distance < 1e-6) normal.set(dx, 0, dz)
    else normal.divideScalar(distance)
    p.addScaledVector(normal, reach - distance)
    const closing =
      (a.speed * scale * dx + a.turn * along * dz - velocity.x) * normal.x +
      (a.speed * scale * dz - a.turn * along * dx - velocity.z) * normal.z -
      velocity.y * normal.y
    if (closing > 0) velocity.addScaledVector(normal, closing * 1.48)
  }

  function contacts(runners, scale) {
    // Resolve simultaneous contacts, e.g. a ball between two paws.
    for (let pass = 0; pass < 3; pass++) {
      for (const a of runners) {
        if (a.airborne) continue
        const root = a.pet.root
        if (Math.abs(p.x - root.position.x) > scale * 2.5 || Math.abs(p.z - root.position.z) > scale * 2.5)
          continue
        const dx = Math.sin(root.rotation.y),
          dz = Math.cos(root.rotation.y)
        const rabbit = a.pet.kind === 0,
          cat = a.pet.kind === 2
        const width = rabbit ? 0.77 : cat ? 0.49 : 0.59
        collide(a, scale, dx, dz, -0.69, 0.62, Math.min(0.44, p.y / scale), width)
        collide(a, scale, dx, dz, -0.64, 0.42, rabbit ? 0.81 : 1.04, width)
        const head = rabbit ? 0.87 : cat ? 0.73 : 0.51
        collide(a, scale, dx, dz, head, head, rabbit ? 1.26 : 1.84, 0.69)
      }
    }
    if (p.x < left || p.x > right) {
      velocity.x = (p.x < left ? 1 : -1) * Math.abs(velocity.x) * 0.59
      p.x = MathUtils.clamp(p.x, left, right)
    }
    if (p.z < back || p.z > front) {
      velocity.z = (p.z < back ? 1 : -1) * Math.abs(velocity.z) * 0.59
      p.z = MathUtils.clamp(p.z, back, front)
    }
    if (p.y < radius) {
      p.y = radius
      velocity.y = Math.max(0, velocity.y)
    }
    shadow.position.y = (0.04 - p.y) / ball.scale.y
    shadow.scale.setScalar(1 + Math.min(0.46, (p.y - radius) * 0.28))
  }
  return { resize, toss, step, contacts }
}
