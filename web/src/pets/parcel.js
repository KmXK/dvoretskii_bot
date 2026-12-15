import * as T from 'three'
import { block, part, paw, shadow } from './props.js'

export function parcel(parent, animal, opening, still) {
  const box = new T.Group()
  parent.add(box)
  const kraft = 0xe7a364,
    edge = 0xffcd88,
    mint = 0x57b8ab,
    cream = 0xfff0cc,
    ink = 0x83452f
  const lid = [],
    inner = []
  shadow(parent, 0, 0, 6, 5.8)
  block(box, ink, 0, 0.07, 0, 2.78, 0.13, 2.72)
  for (const s of [-1, 1]) {
    block(box, s > 0 ? kraft : 0xc07b45, 0, 0.77, s * 1.32, 2.8, 1.54, 0.09)
    block(box, kraft, s * 1.35, 0.77, 0, 0.1, 1.54, 2.59)
    block(box, mint, s * 1.4, 0.77, 0, 0.018, 1.54, 0.51)
    for (const offset of [-0.84, -0.56, 0.56, 0.84]) {
      part(box, new T.SphereGeometry(0.083, 16, 10), ink, s * 1.4, 1.19, offset).scale.x = 0.12
    }
    const flap = new T.Group()
    box.add(flap)
    flap.position.set(s * 1.38, 1.61, 0)
    block(flap, edge, -s * 0.684, 0, 0, 1.36, 0.077, 2.73)
    block(flap, mint, -s * 0.684, 0.04, 0, 1.36, 0.014, 0.51)
    for (const z of [-0.2, 0.2]) block(flap, cream, -s * 0.684, 0.049, z, 1.36, 0.008, 0.024)
    lid.push(flap)
    const tab = new T.Group()
    box.add(tab)
    tab.position.set(0, 1.528, s * 1.32)
    block(tab, s > 0 ? kraft : 0xd59253, 0, 0, -s * 0.34, 2.62, 0.072, 0.68)
    inner.push(tab)
  }
  // Embossed shipping label, corner reinforcements and handling marks.
  const label = new T.Group()
  box.add(label)
  label.position.set(-0.15, 0.74, 1.38)
  label.rotation.z = -0.095
  block(label, ink, 0, -0.018, 0, 1.11, 0.84, 0.052)
  block(label, cream, 0, 0, 0.03, 1.11, 0.84, 0.06)
  paw(label, 0xe26b4c, 0, -0.024, 0.067, 0.336)
  for (const s of [-1, 1]) {
    block(box, edge, s * 1.25, 0.77, 1.369, 0.135, 1.51, 0.016)
    const x = 0.849 + s * 0.105
    block(box, ink, x, 0.44, 1.376, 0.043, 0.265, 0.018)
    part(box, new T.ConeGeometry(0.092, 0.136, 8), ink, x, 0.592, 1.376).scale.z = 0.17
  }
  block(box, ink, 0.849, 0.26, 1.376, 0.452, 0.042, 0.018)
  if (animal) {
    block(box, 0x94daca, 0, 0.83, 0, 2.62, 0.25, 2.57, 0.12)
    box.add(animal.root)
  }
  return (age) => {
    const t = still || !opening ? 2 : age
    const reveal = animal ? T.MathUtils.smoothstep(t, 0, 0.51) : 0
    const lift = animal ? T.MathUtils.smoothstep(t, 0.32, 1.03) : 0
    box.rotation.y = -0.32 + 0.21 * reveal
    box.rotation.z = animal || still ? 0 : 0.047 * Math.sin(age * 19) * Math.max(0, Math.cos(age * 2)) ** 6
    box.scale.setScalar(1 - 0.225 * reveal)
    for (const [i, s] of [-1, 1].entries()) {
      const turn = animal ? T.MathUtils.smoothstep(t, i * 0.065, 0.63 + i * 0.065) : 0
      lid[i].rotation.z = -s * (3.71 * turn + 0.16 * Math.sin(turn * Math.PI))
      inner[i].rotation.x = s * (animal ? 2.97 * T.MathUtils.smoothstep(t, 0.11, 0.7) : 0)
    }
    if (animal) {
      animal.root.visible = lift > 0
      animal.root.scale.setScalar(0.29 + 0.76 * lift)
      animal.root.position.set(
        0,
        0.14 + (animal.kind === 0 ? 1.02 : 0.8) * lift + 0.31 * Math.sin(lift * Math.PI),
        -0.41,
      )
    }
    return lift >= 0.76
  }
}
