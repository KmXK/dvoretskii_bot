import * as T from 'three'

const columns = 40,
  rows = 12
const pi = Math.PI

export function leaf(parent, side, geo) {
  if (!geo) {
    geo = new T.PlaneGeometry(1, 2.4, columns, rows)
    geo.setAttribute('color', new T.BufferAttribute(new Float32Array(geo.attributes.position.count * 3), 3))
  }
  const mesh = new T.Mesh(geo, new T.MeshBasicMaterial({ side, vertexColors: true }))
  mesh.frustumCulled = false
  parent.add(mesh)
  return mesh
}

// Integrate the tangent from the binding out. Both sides share a single
// surface, with a delayed opposite corner when a finger lifts the page.
export function bend(mesh, amount, corner = 0, shadow = 0) {
  const { position, color } = mesh.geometry.attributes
  for (let j = 0; j <= rows; j++) {
    const f = amount + corner * (0.5 - j / rows) * Math.sin(pi * amount) * 0.29
    const lift = Math.sin(pi * f)
    let x = 0,
      z = 0
    for (let i = 0; i <= columns; i++) {
      const u = i / columns,
        k = j * (columns + 1) + i
      const angle = pi * f + (u - 0.5) * 1.76 * lift
      const arch = 0.066 * Math.sin(u * pi) - 0.043 * u
      const light =
        (1 - 0.65 * Math.exp(-u * 14)) *
        (1 - shadow * Math.exp(-u * 3)) *
        (0.86 + 0.14 * Math.sin(u * pi) - 0.25 * Math.sin(angle) ** 2 + 0.14 * lift * Math.cos(u * pi))
      color.setXYZ(k, light, light, light)
      position.setXYZ(k, x, 2.4 * (0.5 - j / rows), z + arch)
      x += Math.cos(angle) / columns
      z += Math.sin(angle) / columns
    }
  }
  position.needsUpdate = color.needsUpdate = true
}
