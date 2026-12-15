import { Vector3 } from 'three'

// Sample the outer coat from around the animal. Each square contributes
// just its nearest vertex, so a folded ear or a dense face mesh cannot
// outweigh an entire flank. Coordinates stay attached to the rest pose.
export function coatCoverage(parts) {
  const point = new Vector3()
  const samples = []
  for (const mesh of parts) {
    mesh.updateWorldMatrix(true, false)
    const { texture, origin, extent } = mesh.userData.mask
    const { width, data } = texture.image
    const grid = (v) => Math.min(width - 1, Math.max(0, Math.floor(v * width)))
    const vertices = mesh.geometry.attributes.position
    for (let i = 0; i < vertices.count; i++) {
      point.fromBufferAttribute(vertices, i).sub(origin).divide(extent)
      const index = 4 * (grid(point.x) + width * (grid(point.y) + width * grid(point.z)))
      point.fromBufferAttribute(vertices, i).applyMatrix4(mesh.matrixWorld)
      if (point.y > 0.065) samples.push({ x: point.x, y: point.y, z: point.z, data, index })
    }
  }
  const views = []
  function project(angle, pitch) {
    const sx = Math.sin(angle),
      cx = Math.cos(angle),
      sy = Math.sin(pitch),
      cy = Math.cos(pitch)
    const pixels = new Map()
    for (const p of samples) {
      const z = cx * p.z - sx * p.x
      const u = Math.round((cx * p.x + sx * p.z) * 11)
      const v = Math.round((cy * p.y - sy * z) * 11)
      const depth = sy * p.y + cy * z
      const key = u + v * 256
      const prev = pixels.get(key)
      if (!prev || depth > prev.depth) pixels.set(key, { depth, p })
    }
    const surface = Array.from(pixels.values(), ({ p }) => p).filter(
      ({ data, index }) => data[index] || data[index + 3],
    )
    if (surface.length)
      views.push({ angle, pitch, surface, dirty: surface.filter(({ data, index }) => data[index]) })
  }
  for (let i = 0; i < 8; i++) project((i * Math.PI) / 4, 0.22)
  for (let i = 0; i < 4; i++) project((i * Math.PI) / 2, 0.86)

  return (tool) => {
    let count = 0,
      total = 0,
      worst = 0,
      view = null
    for (const { surface, dirty, angle, pitch } of views) {
      const area = tool === 'brush' ? surface : dirty
      if (!area.length) continue
      let left = 0
      for (const { data, index } of area) {
        if (
          tool === 'brush'
            ? data[index + 2] < 128
            : tool === 'foam'
              ? data[index + 1] < 180
              : data[index] > 72 || data[index + 1] > 72
        )
          left++
      }
      if (left / area.length > worst) {
        worst = left / area.length
        view = { angle, pitch }
      }
      count += left
      total += area.length
    }
    // Allow isolated specks, but never finish with a large patch on one side.
    const ratio = 1 - count / Math.max(1, total)
    return { ratio, complete: ratio >= 0.985 && worst <= 0.035, view }
  }
}

// Show the same patch from another side if it remains behind a paw or
// ear. Alternate the direction to avoid getting stuck between two views.
export function nextView(view, angle, pitch, side) {
  const turn = 2 * Math.PI
  const yaw = view.angle + Math.round((angle - view.angle) / turn) * turn
  if (Math.abs(yaw - angle) < 0.18 && Math.abs(view.pitch - pitch) < 0.1) {
    return { angle: yaw + (side * Math.PI) / 3, pitch: view.pitch > 0.5 ? 0.54 : 0.08, side: -side }
  }
  return { angle: yaw, pitch: view.pitch, side }
}
