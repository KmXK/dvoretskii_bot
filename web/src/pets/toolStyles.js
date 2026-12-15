// The shop, dock and 3D tools use the same colours and embossed badges.
const originals = {
  foam: { name: 'Облачко', light: '#b8e4fa', dark: '#72abd8' },
  sponge: { name: 'Листочек', light: '#afe2bb', dark: '#71bc99' },
  brush: { name: 'Мёд', light: '#f5b571', dark: '#cb753c' },
}

const specials = [
  {
    name: 'Малинка',
    light: '#ffacba',
    dark: '#dc5571',
    badge: [
      [0, 9],
      [-9, 0],
      [-9, -5],
      [-6, -8],
      [-3, -8],
      [0, -5],
      [3, -8],
      [6, -8],
      [9, -5],
      [9, 0],
    ],
  },
  {
    name: 'Лагуна',
    light: '#65dfd4',
    dark: '#22899d',
    badge: [
      [0, -10],
      [3, -4],
      [10, -3],
      [5, 2],
      [6, 9],
      [0, 6],
      [-6, 9],
      [-5, 2],
      [-10, -3],
      [-3, -4],
    ],
  },
  {
    name: 'Сирень',
    light: '#cfb3fc',
    dark: '#865abe',
    badge: Array.from({ length: 48 }, (_, i) => {
      const t = (i * Math.PI) / 24
      const r = 7 + 2.6 * Math.cos(6 * t)
      return [r * Math.cos(t), r * Math.sin(t)]
    }),
  },
]
export function toolStyle(tool, variant = 0) {
  return specials[variant - 1] ?? originals[tool]
}
