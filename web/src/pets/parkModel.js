import * as T from 'three'
import { block, part, paw, shadow } from './props.js'

// Units match the walking models. The grass is y=0 and the bottom sits on the table.
export const unit = 0.032
export const base = 0.48
export const width = 8.6
export const height = 10.4

function island(parent, size, y, depth, color) {
  const shape = new T.Shape()
  const a = size / 2 - 1.65
  for (let i = 0; i < 4; i++) {
    const start = ((i - 1) * Math.PI) / 2
    shape.absarc(i === 0 || i === 1 ? a : -a, i === 1 || i === 2 ? a : -a, 1.65, start, start + Math.PI / 2)
  }
  const geo = new T.ExtrudeGeometry(shape, {
    depth,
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
  island(parent, 10.1, -base + 0.09, 0.16, 0xbf7444)
  island(parent, 10.32, -0.22, 0.13, 0xa2d865)
  shadow(parent, 0.22, 0.32, 16, 16, 0.6).position.y = -base - 0.01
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
    [-4.26, -3.13, 0.95],
    [-4.62, -1.7, 0.69],
    [-4.73, 1.84, 0.54],
    [-2.4, -4.46, 0.73],
    [1.62, -4.63, 0.62],
    [3.76, -4.02, 1.11],
    [4.57, -2.63, 0.66],
    [4.65, 1.36, 0.69],
    [4.46, 2.2, 0.47],
    [-3.88, 4.2, 0.67],
    [-2.94, 4.66, 0.48],
    [3.3, 4.52, 0.49],
  ].entries())
    bush(x, z, r, i % 2)

  // A forked cherry tree and short white pickets along the back of the lawn.
  part(parent, new T.CylinderGeometry(0.16, 0.32, 2.6, 12), 0x955532, -3.53, 1.27, -3.98)
  for (const s of [-1, 1])
    part(
      parent,
      new T.CylinderGeometry(0.12, 0.2, 1.24, 10),
      0xa86539,
      -3.53 + s * 0.42,
      1.85,
      -3.98,
    ).rotation.z = -s * 0.9
  for (let i = 0; i < 22; i++) {
    const t = i * 2.4
    const u = Math.sqrt(i / 22)
    oval(
      [0xff8493, 0xffa0aa, 0xffbec5][i % 3],
      -3.53 + u * Math.cos(t) * 1.25,
      3.76 - u * u * 1.27,
      -3.98 + u * Math.sin(t),
      0.66 + random() * 0.31,
    )
  }
  for (let i = 0; i < 8; i++) {
    block(parent, 0xfff0cc, -2.26 + 0.63 * i, 0.57, -4.85, 0.41, 1.22 + 0.13 * Math.cos(i), 0.19, 0.09)
  }
  block(parent, 0xf6c991, 0, 0.49, -4.74, 5, 0.26, 0.16)
  block(parent, 0x925232, 3.1, 0.94, -4.41, 0.23, 1.98, 0.23)
  block(parent, 0xde8344, 3.1, 1.93, -4.35, 1.56, 1.21, 0.24, 0.12)
  paw(parent, 0xffefbf, 3.1, 1.95, -4.2, 0.5)

  for (let i = 0; i < 110; i++) {
    const t = i * 2.4
    const r = 4.24 + random() * 0.68
    const distance = r / Math.max(0.75, Math.abs(Math.sin(t)), Math.abs(Math.cos(t)))
    const x = Math.sin(t) * distance
    const z = Math.cos(t) * distance
    if ((Math.abs(x) < 1.8 && z > 0) || Math.hypot(x, z) > 6.35) continue
    if (i % 3) {
      for (let j = -1; j <= 1; j++)
        oval(j ? 0x549f40 : 0x76bd35, x + j * 0.08, 0.08, z, 0.054, random() * 0.15 + 0.15, 0.072, t, j * 0.6)
    } else bloom(x, 0.12, z, 0.09 + random() * 0.05, i % 2 ? 0xfffbdf : 0xff7392)
  }
  for (let i = 0; i < 85; i++)
    oval(
      i % 2 ? 0x91ce5a : 0xb7e671,
      random() * 8 - 4,
      0,
      random() * 8 - 4,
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
      4.54 + 0.2 * (i % 2),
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
