import * as T from 'three'
import { part, block, paw, shadow } from './props.js'

function carrot(bite) {
  const root = part(bite, new T.ConeGeometry(0.094, 0.35, 14), 0xff852b, 0, 0, 0)
  root.rotation.z = Math.PI / 2
  part(bite, new T.SphereGeometry(0.093, 14, 10), 0xff852b, 0.17, 0, 0).scale.x = 0.48
  for (const i of [-1, 0, 1]) {
    const leaf = part(
      bite,
      new T.SphereGeometry(0.056, 10, 8),
      i ? 0x78b631 : 0xb5db47,
      0.27,
      0.025,
      i * 0.063,
    )
    leaf.scale.set(2, 0.55, 0.79)
    leaf.rotation.set(0, -i * 0.7, 0.31)
  }
}

function biscuit(bite) {
  block(bite, 0xf5b455, 0, 0, 0, 0.34, 0.09, 0.122, 0.044)
  for (const s of [-1, 1]) {
    for (const z of [-0.059, 0.059]) {
      part(bite, new T.SphereGeometry(0.084, 12, 8), 0xf5b455, s * 0.161, 0, z).scale.y = 0.64
    }
    part(bite, new T.SphereGeometry(0.017, 8, 6), 0xac6032, s * 0.053, 0.044, 0).scale.y = 0.27
  }
}

function salmon(bite) {
  block(bite, 0xe8694d, 0, 0, 0, 0.362, 0.135, 0.193, 0.055)
  for (const x of [-0.088, 0, 0.088]) {
    block(bite, 0xffd5a5, x, 0.065, 0, 0.022, 0.011, 0.157).rotation.y = -0.31
  }
}

const treats = [carrot, biscuit, salmon]
export function supper(parent, kind, still = false) {
  const dish = new T.Group()
  parent.add(dish)
  const distance = kind === 0 ? 1.94 : 1.61
  dish.position.y = 0.027
  shadow(dish, 0, 0, 1.98, 1.82)
  const glaze = [0x57b8a5, 0xe87559, 0x829edb][kind]
  function pottery(profile, color) {
    return part(
      dish,
      new T.LatheGeometry(
        profile.map(([r, y]) => new T.Vector2(r, y)),
        48,
      ),
      color,
      0,
      0,
      0,
    )
  }
  pottery(
    [
      [0, 0],
      [0.61, 0],
      [0.66, 0.034],
      [0.66, 0.093],
      [0.593, 0.293],
      [0.6, 0.32],
    ],
    glaze,
  )
  pottery(
    [
      [0.6, 0.32],
      [0.618, 0.342],
      [0.61, 0.372],
      [0.58, 0.39],
      [0.539, 0.38],
      [0.508, 0.308],
      [0.453, 0.178],
      [0.361, 0.138],
      [0, 0.138],
    ],
    0xffefcf,
  )
  pottery(
    [
      [0.661, 0.061],
      [0.662, 0.088],
    ],
    0xffcc79,
  )
  paw(dish, 0xfff0ce, 0, 0.205, 0.628, 0.103)
  const portions = []
  // Disappear in groups from the top of the pile down, in time with the jaw.
  for (let i = 0; i < 4; i++) {
    const portion = new T.Group()
    dish.add(portion)
    portions.push(portion)
    if (i === 3) {
      for (let j = 0; j < 20; j++) {
        const r = 0.094 * Math.sqrt(j)
        const color = [
          [0x83bc47, 0xc3d64e],
          [0x9d542c, 0xc78241],
          [0xee9973, 0xda6548],
        ][kind][j % 2]
        const chunk = part(
          portion,
          new T.SphereGeometry(0.1, 10, 8),
          color,
          r * Math.sin(j * 2.4),
          0.23,
          r * Math.cos(j * 2.4),
        )
        chunk.scale.set(1, 0.86, 1.16)
      }
    } else {
      for (const s of [-1, 1]) {
        const bite = new T.Group()
        portion.add(bite)
        bite.position.set(s * (i === 0 ? 0.126 : 0.201), 0.508 - 0.092 * i, s * (i === 0 ? 0.078 : 0.191))
        bite.rotation.set(0.27 * s, 0.47 + i * 1.5 + (s === 1 ? Math.PI : 0), s * 0.08)
        treats[kind](bite)
      }
    }
  }
  const interval = 0.44
  return (age, nibble, head) => {
    const bite = Math.cos(((age - 0.81) * 2 * Math.PI) / interval)
    head.rotation.x += nibble * (0.46 + 0.082 * bite)
    head.position.y -= nibble * ([0.11, 0.58, 0.73][kind] + 0.049 * bite)
    const arrive = T.MathUtils.smoothstep(age, 0, 0.42)
    const leave = T.MathUtils.smoothstep(age, 2.92, 3.4)
    const visible = still ? 1 : arrive * (1 - leave)
    dish.scale.setScalar(visible)
    dish.position.z = distance + 0.87 * (1 - visible)
    for (const [i, portion] of portions.entries()) {
      const t = age - 0.77 - i * interval
      const eat = T.MathUtils.smoothstep(t, 0, 0.26)
      portion.scale.setScalar(1 - eat)
      portion.position.set(0, 0.46 * eat, -0.23 * eat)
      portion.visible = eat < 1
    }
    return leave === 1
  }
}
