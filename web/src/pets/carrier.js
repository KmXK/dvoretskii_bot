import * as T from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

function outline(w, h, r) {
  const path = new T.Shape()
  path.moveTo(-w / 2 + r, 0)
  path.lineTo(w / 2 - r, 0)
  path.quadraticCurveTo(w / 2, 0, w / 2, r)
  path.lineTo(w / 2, h - r)
  path.quadraticCurveTo(w / 2, h, w / 2 - r, h)
  path.lineTo(-w / 2 + r, h)
  path.quadraticCurveTo(-w / 2, h, -w / 2, h - r)
  path.lineTo(-w / 2, r)
  path.quadraticCurveTo(-w / 2, 0, -w / 2 + r, 0)
  return path
}

export function carrier(parent, animal, pet) {
  const mint = 0x75c9bb,
    deep = 0x3e948e,
    cream = 0xffefd0,
    peach = 0xff8664
  const shell = new T.Group()
  parent.add(shell)
  const door = new T.Group()
  shell.add(door)
  door.position.set(1.43, 0.25, 1.93)
  function add(group, geometry, color, x, y, z) {
    const mesh = new T.Mesh(geometry, new T.MeshPhongMaterial({ color, shininess: 27, specular: 0x34302c }))
    mesh.position.set(x, y, z)
    group.add(mesh)
    return mesh
  }
  function box(group, color, x, y, z, w, h, d, r) {
    return add(group, new RoundedBoxGeometry(w, h, d, 3, r), color, x, y, z)
  }
  function frame(group, color, x, y, z, w, h, r, lip, depth, bevel) {
    const shape = outline(w, h, r)
    const cut = outline(w - 2 * lip, h - 2 * lip, r - lip)
    const hole = new T.Path(cut.getPoints().map((v) => v.add(new T.Vector2(0, lip))))
    shape.holes.push(hole)
    return add(
      group,
      new T.ExtrudeGeometry(shape, { depth, bevelSegments: 4, bevelThickness: bevel, bevelSize: bevel }),
      color,
      x,
      y,
      z,
    )
  }
  // The animal, cushion and hinged door all share the same local floor.
  shell.add(animal.root)
  animal.root.scale.setScalar(pet.kind === 0 && pet.ears ? 0.78 : pet.kind === 0 ? 0.935 : 0.885)
  animal.root.position.set(-0.16, 0.56, 0.26)
  frame(shell, mint, 0, 0.1, -1.75, 3.15, 3.48, 0.9, 0.13, 3.45, 0.075)
  add(
    shell,
    new T.ExtrudeGeometry(outline(3.08, 3.38, 0.88), { depth: 0.14, bevelSize: 0.06, bevelThickness: 0.06 }),
    deep,
    0,
    0.15,
    -1.85,
  )
  add(shell, new T.ShapeGeometry(outline(2.94, 3.15, 0.84)), 0x496967, 0, 0.23, -1.63)
  box(shell, deep, 0, 0.24, 0, 3.22, 0.39, 3.61, 0.19)
  box(shell, 0xffbb91, 0, 0.47, 0.08, 2.77, 0.18, 3.34, 0.09)
  frame(shell, cream, 0, 0.14, 1.72, 3.14, 3.35, 0.86, 0.17, 0.13, 0.06)
  frame(shell, deep, 0, 3.55, -0.12, 1.52, 0.68, 0.31, 0.12, 0.24, 0.05)
  for (const s of [-1, 1]) {
    box(shell, cream, s * 0.68, 3.65, 0, 0.37, 0.14, 0.49, 0.068)
    for (const z of [-1.22, 1.22]) box(shell, deep, s * 1.17, 0.08, z, 0.4, 0.16, 0.51, 0.07)
    for (let i = -2; i <= 2; i++) {
      box(shell, 0xabe1cb, s * 1.65, 2.25, i * 0.51, 0.054, 0.94, 0.26, 0.026)
      box(shell, 0x316965, s * 1.675, 2.27, i * 0.51, 0.048, 0.84, 0.19, 0.024)
    }
    box(shell, cream, s * 1.65, 1.13, 0, 0.09, 0.13, 3.37, 0.04)
  }
  for (const y of [0.93, 2.58]) box(shell, deep, 1.43, y, 1.94, 0.19, 0.38, 0.22, 0.094)
  frame(door, deep, -1.43, 0, 0, 2.8, 3.11, 0.73, 0.079, 0.06, 0.035)
  const glass = add(door, new T.ShapeGeometry(outline(2.71, 3.02, 0.68)), 0xbce7ff, -1.43, 0.04, 0.034)
  Object.assign(glass.material, { transparent: true, opacity: 0.064, side: T.DoubleSide, depthWrite: false })
  for (const x of [-2.49, -2.31]) {
    box(door, cream, x, 2.4, 0.068, 0.045, x === -2.49 ? 0.41 : 0.23, 0.04, 0.02).rotation.z = -0.49
  }
  const clasp = box(door, peach, -2.82, 1.48, 0.065, 0.37, 0.58, 0.24, 0.11)
  const badge = add(door, new T.SphereGeometry(0.26, 24, 16), peach, -1.43, 0.06, 0.075)
  badge.scale.z = 0.43
  for (const [x, y, r] of [
    [0, -0.045, 0.09],
    [-0.115, 0.045, 0.04],
    [0, 0.112, 0.048],
    [0.115, 0.045, 0.04],
  ]) {
    const pad = add(door, new T.SphereGeometry(r, 12, 8), cream, x - 1.43, 0.06 + y, 0.18)
    pad.scale.z = 0.4
  }
  const shadow = add(parent, new T.PlaneGeometry(6.6, 6.6), 0x593321, 0, 0, 0)
  shadow.rotation.x = -Math.PI / 2
  const tex = document.createElement('canvas')
  tex.width = tex.height = 128
  const ctx = tex.getContext('2d')
  const gradient = ctx.createRadialGradient(64, 64, 15, 64, 64, 64)
  gradient.addColorStop(0, '#fff')
  gradient.addColorStop(1, '#fff0')
  ctx.fillStyle = gradient
  ctx.fillRect(0, 0, 128, 128)
  Object.assign(shadow.material, { map: new T.CanvasTexture(tex), transparent: true, depthWrite: false })
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  let start, depart
  return (t, angle, leaving) => {
    start ??= t
    const age = t - start
    const closed = reduced || leaving ? 1 : T.MathUtils.smoothstep(age, 0.28, 1.23)
    door.rotation.y = 1.36 * (1 - closed)
    clasp.rotation.z = -1.42 * (1 - T.MathUtils.smoothstep(age, 1.21, 1.5))
    depart = leaving ? (depart ?? t) : null
    const travel = depart === null ? 0 : T.MathUtils.smoothstep(t - depart, 0, 1.04)
    shell.rotation.y = angle + 0.13 * (1 - closed)
    shell.rotation.z = -0.07 * Math.sin(travel * Math.PI)
    shell.position.set(6 * travel ** 2, 1.2 * travel, 0)
    shadow.position.x = shell.position.x
    shadow.material.opacity = 0.67 * (1 - travel)
  }
}
