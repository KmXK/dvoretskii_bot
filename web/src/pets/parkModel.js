import * as T from 'three'
import { tilt } from './garden.js'
import { block, part, paw, shadow } from './props.js'

// Units match the walking models. The grass is y=0 and the bottom sits on the table.
export const unit = 0.032
export const base = 0.48
// Four full-size walkers per row, three rows. The yard simulation projects
// its 45% walking band onto the screen, while the park uses actual ground units.
export const width = 13.6
export const depth = 15.4
export const height = (depth * tilt) / 0.45
export const corner = 1.65
export const edgeX = width / 2 + 0.95
export const edgeZ = depth / 2 + 0.95

function outline(inset) {
  const shape = new T.Shape()
  const a = edgeX - corner - inset
  const b = edgeZ - corner - inset
  for (let i = 0; i < 4; i++) {
    const start = ((i - 1) * Math.PI) / 2
    shape.absarc(i === 0 || i === 1 ? a : -a, i === 1 || i === 2 ? b : -b, corner, start, start + Math.PI / 2)
  }
  return shape
}

export function placementMarker() {
  const shape = outline(0)
  shape.holes.push(outline(0.14))
  const frame = new T.ShapeGeometry(shape)
  frame.rotateX(-Math.PI / 2)
  frame.scale(unit, unit, unit)
  const marker = new T.Mesh(frame, new T.MeshBasicMaterial({ color: 0xffffff }))
  marker.visible = false
  return marker
}

function island(parent, inset, y, thickness, color) {
  const geo = new T.ExtrudeGeometry(outline(inset), {
    depth: thickness,
    bevelThickness: 0.09,
    bevelSize: 0.11,
    bevelSegments: 4,
  })
  geo.rotateX(-Math.PI / 2)
  return part(parent, geo, color, 0, y, 0)
}

// Batch the leaves, flowers and stones into a single draw call.
function foliage(parent) {
  const pieces = []
  function oval(color, x, y, z, w, h = w, d = w, spin = 0, lean = 0) {
    const piece = new T.Object3D()
    piece.position.set(x, y, z)
    piece.scale.set(w, h, d)
    piece.rotation.set(0, spin, lean)
    piece.updateMatrix()
    pieces.push([piece.matrix, new T.Color(color)])
  }
  function finish() {
    const mesh = new T.InstancedMesh(
      new T.SphereGeometry(1, 12, 9),
      new T.MeshLambertMaterial(),
      pieces.length,
    )
    pieces.forEach(([matrix, color], i) => {
      mesh.setMatrixAt(i, matrix)
      mesh.setColorAt(i, color)
    })
    parent.add(mesh)
  }
  return { oval, finish }
}

export function landscape(parent) {
  const { oval, finish } = foliage(parent)
  island(parent, 0.22, -base + 0.09, 0.16, 0xbf7444)
  island(parent, 0.11, -0.22, 0.13, 0xa2d865)
  shadow(parent, 0.22, 0.32, edgeX * 3, edgeZ * 3, 0.6).position.y = -base - 0.01
  let seed = 41
  function random() {
    seed = (seed * 16807) % 2147483647
    return seed / 2147483647
  }
  function bloom(x, y, z, r, color) {
    for (let j = 0; j < 5; j++) {
      const t = j * Math.PI * 0.4
      oval(color, x + Math.cos(t) * r, y, z + Math.sin(t) * r, r * 0.8, r * 0.49, r * 0.68, -t)
    }
    oval(0xffb12f, x, y + r * 0.38, z, r * 0.73)
  }
  function bush(x, z, r, light) {
    const greens = light ? [0x579e43, 0x7cc944, 0xaade4c] : [0x208567, 0x37b878, 0x6ad277]
    shadow(parent, x, z, r * 4.1, r * 3.2, 0.33)
    oval(greens[0], x, r * 0.32, z, r, r * 0.75, r * 0.86)
    for (let i = 0; i < 9; i++) {
      const t = i * 2.4
      const u = i * 0.087
      oval(greens[i % 3], x + r * u * Math.cos(t), r * (0.92 - u), z + r * u * Math.sin(t), r * 0.51)
    }
    for (let i = 0; i < 7; i++) {
      const t = random() * Math.PI * 2
      const u = random() * 0.68
      oval(
        i % 2 ? 0xff807b : 0xffdf7c,
        x + Math.sin(t) * u * r,
        r * (1.38 - u),
        z + Math.cos(t) * u * r,
        0.088,
      )
    }
  }
  for (const [i, [x, z, r]] of [
    [-6.83, -6.31, 1.12],
    [-7.1, -4.9, 0.81],
    [-7.15, -1.82, 0.55],
    [-7.1, 2.71, 0.87],
    [-6.96, 3.68, 0.54],
    [-4.2, -7.92, 0.85],
    [-3.23, -8.13, 0.6],
    [2.91, -7.99, 0.79],
    [5.92, -7.38, 1.32],
    [6.97, -6.06, 0.83],
    [7.03, -3.1, 0.74],
    [7.2, 1.76, 0.67],
    [7.08, 2.78, 0.52],
    [-6.44, 7.41, 0.88],
    [-5.37, 7.98, 0.61],
    [-3.75, 8.08, 0.47],
    [5.11, 8.02, 0.62],
    [6.37, 7.45, 0.86],
  ].entries())
    bush(x, z, r, i % 2)

  // A forked cherry tree and short white pickets along the back of the lawn.
  part(parent, new T.CylinderGeometry(0.16, 0.32, 2.6, 12), 0x955532, -5.73, 1.27, -7.57)
  for (const s of [-1, 1])
    part(
      parent,
      new T.CylinderGeometry(0.12, 0.2, 1.24, 10),
      0xa86539,
      -5.73 + s * 0.42,
      1.85,
      -7.57,
    ).rotation.z = -s * 0.9
  for (let i = 0; i < 22; i++) {
    const t = i * 2.4
    const u = Math.sqrt(i / 22)
    oval(
      [0xff8493, 0xffa0aa, 0xffbec5][i % 3],
      -5.73 + u * Math.cos(t) * 1.25,
      3.76 - u * u * 1.27,
      -7.57 + u * Math.sin(t),
      0.66 + random() * 0.31,
    )
  }
  for (let i = 0; i < 12; i++) {
    block(parent, 0xfff0cc, -3.465 + 0.63 * i, 0.57, -8.29, 0.41, 1.22 + 0.13 * Math.cos(i), 0.19, 0.09)
  }
  block(parent, 0xf6c991, 0, 0.49, -8.18, 7.7, 0.26, 0.16)
  block(parent, 0x925232, 4.69, 0.94, -7.85, 0.23, 1.98, 0.23)
  block(parent, 0xde8344, 4.69, 1.93, -7.79, 1.56, 1.21, 0.24, 0.12)
  paw(parent, 0xffefbf, 4.69, 1.95, -7.64, 0.5)

  for (let i = 0; i < 180; i++) {
    const t = i * 2.4
    const inset = 0.36 + random() * 0.68
    const distance = 1 / Math.max(Math.abs(Math.sin(t)), Math.abs(Math.cos(t)))
    const x = Math.sin(t) * distance * (edgeX - inset)
    const z = Math.cos(t) * distance * (edgeZ - inset)
    if ((Math.abs(x) < 1.8 && z > 0) || (Math.abs(x) > edgeX - 1 && Math.abs(z) > edgeZ - 1)) continue
    if (i % 3) {
      for (let j = -1; j <= 1; j++)
        oval(j ? 0x549f40 : 0x76bd35, x + j * 0.08, 0.08, z, 0.054, random() * 0.15 + 0.15, 0.072, t, j * 0.6)
    } else bloom(x, 0.12, z, 0.09 + random() * 0.05, i % 2 ? 0xfffbdf : 0xff7392)
  }
  for (let i = 0; i < 185; i++)
    oval(
      i % 2 ? 0x91ce5a : 0xb7e671,
      (random() - 0.5) * width,
      0,
      (random() - 0.5) * depth,
      0.055 + random() * 0.07,
      0.009,
      0.05,
      random(),
    )
  for (let i = 0; i < 5; i++)
    oval(
      i % 2 ? 0xffdead : 0xffedc1,
      (i - 2) * 0.68,
      0.01,
      edgeZ - 0.71 + 0.2 * (i % 2),
      0.36,
      0.065,
      0.235,
      i * 0.09,
    )
  finish()
}

export function mushroom(parent) {
  const prop = new T.Group()
  parent.add(prop)
  const { oval, finish } = foliage(prop)
  shadow(prop, 0, 0, 1.85, 1.85)
  oval(0xffedc7, 0, 0.36, 0, 0.31, 0.46, 0.31)
  oval(0xef5542, 0, 0.73, 0, 0.59, 0.42, 0.59)
  oval(0xffecd0, 0, 1.14, 0, 0.13, 0.032, 0.13)
  for (let i = 0; i < 6; i++)
    oval(0xffecd0, 0.43 * Math.cos((i * Math.PI) / 3), 0.98, 0.43 * Math.sin((i * Math.PI) / 3), 0.1)
  finish()
  prop.visible = false
  return prop
}
