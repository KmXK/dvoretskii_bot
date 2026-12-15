import {
  DataTexture,
  Group,
  LinearFilter,
  LinearMipmapLinearFilter,
  Mesh,
  MeshPhongMaterial,
  SphereGeometry,
  SRGBColorSpace,
} from 'three'
import { shadow } from './props.js'

export const balls = [
  { id: 'ball', name: 'Полосатый мяч' },
  { id: 'football', name: 'Футбольный мяч' },
  { id: 'tennis', name: 'Теннисный мяч' },
  { id: 'beach', name: 'Пляжный мяч' },
  { id: 'basket', name: 'Баскетбольный мяч' },
]

const white = 0xfff6df
const ink = 0x38374b
const panels = [0xff635e, white, 0x52bee9, white, 0xffcb37, white, 0x44c99e, white]

// A football's twelve pentagons are centred on the vertices of an
// icosahedron. Truncating each edge at one third leaves the hexagons.
const vertices = []
const phi = (1 + Math.sqrt(5)) / 2
for (const a of [-1, 1]) for (const b of [-phi, phi]) vertices.push([0, a, b], [a, b, 0], [b, 0, a])
function football(x, y, z) {
  let first = -Infinity,
    second = -Infinity
  for (const [a, b, c] of vertices) {
    const dot = a * x + b * y + c * z
    if (dot > first) {
      second = first
      first = dot
    } else if (dot > second) second = dot
  }
  if (second < 0.775 * first) return ink
  return first - second < 0.022 ? 0xb8b3b0 : white
}

function paint(id, x, y, z) {
  switch (id) {
    case 'football':
      return football(x, y, z)
    case 'tennis':
      return Math.abs(y - 0.64 * (x * x - z * z)) < 0.105 ? white : 0xb9e039
    case 'beach':
      return Math.abs(y) > 0.967 ? white : panels[Math.floor((Math.atan2(z, x) / Math.PI + 1) * 4) % 8]
    case 'basket': {
      const seam = Math.min(Math.abs(x), Math.abs(y), Math.abs(Math.abs(z) - 0.77 + 0.22 * y * y))
      return seam < 0.045 ? 0x663832 : 0xff853c
    }
    default:
      return Math.abs(y) < 0.19 ? white : 0xf78078
  }
}

// Paint in unit sphere coordinates to keep the seams continuous as the
// ball rotates. Only the map changes when switching during a throw.
function pattern(id) {
  const w = 256,
    h = 128
  const pixels = new Uint8Array(w * h * 4)
  for (let row = 0; row < h; row++) {
    const latitude = ((row + 0.5) / h - 0.5) * Math.PI
    const radius = Math.cos(latitude)
    for (let col = 0; col < w; col++) {
      const angle = ((col + 0.5) * 2 * Math.PI) / w
      const color = paint(id, -radius * Math.cos(angle), Math.sin(latitude), radius * Math.sin(angle))
      const offset = 4 * (row * w + col)
      pixels[offset] = color >> 16
      pixels[offset + 1] = color >> 8
      pixels[offset + 2] = color
      pixels[offset + 3] = 255
    }
  }
  const texture = new DataTexture(pixels, w, h)
  texture.colorSpace = SRGBColorSpace
  texture.generateMipmaps = true
  texture.minFilter = LinearMipmapLinearFilter
  texture.magFilter = LinearFilter
  texture.name = id
  texture.needsUpdate = true
  return texture
}

export function yardBall(parent, id) {
  const ball = new Group()
  parent.add(ball)
  shadow(ball, 0, 0, 0.83, 0.83)
  const shell = new Mesh(
    new SphereGeometry(0.268, 40, 28),
    new MeshPhongMaterial({ map: pattern(id), shininess: 34, specular: 0x393435 }),
  )
  shell.rotation.set(-0.25, 0.25, 0.35)
  ball.add(shell)
  return ball
}
export function changeBall(ball, id) {
  const material = ball.children[1].material
  if (material.map.name === id) return
  material.map.dispose()
  material.map = pattern(id)
}
