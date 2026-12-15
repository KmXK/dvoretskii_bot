import * as T from 'three'

// Horizontal cross-sections from crown to chin. Each ring specifies
// height, half-width, back, front and optional lateral bend.
export const heads = [
  [
    [0.626, 0, -0.074, -0.074],
    [0.611, 0.278, -0.312, 0.211],
    [0.555, 0.413, -0.474, 0.423],
    [0.418, 0.521, -0.577, 0.565],
    [0.235, 0.555, -0.62, 0.635],
    [0.077, 0.543, -0.628, 0.655],
    [-0.064, 0.574, -0.602, 0.696],
    [-0.204, 0.609, -0.551, 0.706],
    [-0.35, 0.604, -0.429, 0.641],
    [-0.46, 0.544, -0.288, 0.578],
    [-0.537, 0.374, -0.127, 0.468],
    [-0.58, 0.15, 0.018, 0.349],
    [-0.589, 0, 0.175, 0.175],
  ],
  [
    [0.635, 0, -0.02, -0.02],
    [0.593, 0.294, -0.26, 0.209],
    [0.48, 0.5, -0.456, 0.41],
    [0.33, 0.63, -0.565, 0.526],
    [0.14, 0.696, -0.631, 0.601],
    [0, 0.708, -0.647, 0.617],
    [-0.109, 0.697, -0.63, 0.66],
    [-0.211, 0.671, -0.573, 0.836],
    [-0.332, 0.622, -0.466, 0.929],
    [-0.44, 0.52, -0.325, 0.894],
    [-0.536, 0.366, -0.094, 0.766],
    [-0.585, 0.182, 0.175, 0.633],
    [-0.61, 0, 0.46, 0.46],
  ],
  [
    [0.636, 0, -0.035, -0.035],
    [0.602, 0.293, -0.31, 0.254],
    [0.5, 0.516, -0.505, 0.456],
    [0.327, 0.66, -0.608, 0.576],
    [0.135, 0.723, -0.657, 0.617],
    [-0.028, 0.732, -0.643, 0.596],
    [-0.151, 0.748, -0.598, 0.633],
    [-0.254, 0.72, -0.521, 0.686],
    [-0.362, 0.628, -0.406, 0.675],
    [-0.46, 0.472, -0.251, 0.571],
    [-0.526, 0.265, -0.086, 0.492],
    [-0.55, 0, 0.219, 0.219],
  ],
]

export function earShape(kind, high) {
  if (kind === 0 && !high)
    return [
      [0.119, 0, -0.088, -0.088, -0.073],
      [0.069, 0.118, -0.247, 0.105, 0.018],
      [-0.062, 0.166, -0.324, 0.152, 0.147],
      [-0.229, 0.177, -0.371, 0.174, 0.241],
      [-0.465, 0.162, -0.431, 0.174, 0.332],
      [-0.728, 0.153, -0.513, 0.138, 0.411],
      [-0.93, 0.15, -0.579, 0.082, 0.475],
      [-1.083, 0.138, -0.549, 0.018, 0.496],
      [-1.169, 0.107, -0.506, -0.066, 0.511],
      [-1.224, 0.063, -0.481, -0.155, 0.512],
      [-1.245, 0, -0.319, -0.319, 0.51],
    ]
  if (kind === 0)
    return [
      [1.03, 0, 0, 0, 0.334],
      [0.974, 0.114, -0.065, 0.066, 0.328],
      [0.789, 0.184, -0.1, 0.087, 0.301],
      [0.504, 0.195, -0.121, 0.111, 0.225],
      [0.174, 0.143, -0.126, 0.14, 0.124],
      [-0.103, 0.133, -0.15, 0.135, 0.026],
      [-0.21, 0, 0, 0, 0],
    ]
  if (kind === 1 && !high)
    return [
      [0.112, 0, -0.03, -0.03, -0.042],
      [0.067, 0.144, -0.241, 0.173, 0.035],
      [-0.083, 0.195, -0.326, 0.272, 0.156],
      [-0.307, 0.188, -0.358, 0.333, 0.238],
      [-0.586, 0.17, -0.37, 0.362, 0.27],
      [-0.798, 0.178, -0.315, 0.338, 0.266],
      [-0.967, 0.16, -0.21, 0.287, 0.238],
      [-1.055, 0.097, -0.108, 0.181, 0.235],
      [-1.089, 0, 0.052, 0.052, 0.221],
    ]
  if (kind === 2 && high)
    return [
      [0.189, 0, 0.032, 0.032, 0.073],
      [0.161, 0.126, -0.126, 0.126, 0.102],
      [0.081, 0.217, -0.2, 0.199, 0.122],
      [-0.034, 0.23, -0.187, 0.285, 0.161],
      [-0.161, 0.204, -0.099, 0.36, 0.19],
      [-0.229, 0.127, 0.106, 0.375, 0.182],
      [-0.269, 0, 0.301, 0.301, 0.157],
    ]
  return [
    [0.561, 0, -0.021, -0.021, 0.239],
    [0.514, 0.067, -0.084, 0.034, 0.223],
    [0.389, 0.146, -0.157, 0.13, 0.171],
    [0.233, 0.223, -0.214, 0.196, 0.112],
    [0.032, 0.29, -0.222, 0.262, 0.074],
    [-0.133, 0.29, -0.183, 0.27, 0.044],
    [-0.257, 0, 0, 0, 0],
  ]
}

function spline(a, b, c, d, t) {
  const m = (c - a) * 0.5,
    n = (d - b) * 0.5
  return b + t * (m + t * (3 * (c - b) - 2 * m - n + t * (2 * (b - c) + m + n)))
}
const bell = (x) => Math.exp(-x * x)

// Keep the original sphere UVs for grooming. The actual surface follows
// interpolated rings, with local sculpting for sockets and cheeks.
export function surface(profile, part, kind, small, high = false) {
  const geo = new T.SphereGeometry(
    1,
    small ? 18 : part === 'head' ? 96 : 64,
    small ? 12 : part === 'head' ? 72 : 44,
  )
  const { position, uv } = geo.attributes
  const last = profile.length - 1
  const ring = (i) => profile[Math.min(last, Math.max(0, i))]
  for (let i = 0; i < position.count; i++) {
    const u = uv.getX(i),
      v = uv.getY(i)
    const k = (1 - v) * last,
      j = Math.floor(k),
      f = k - j
    function sample(axis) {
      return spline(
        ring(j - 1)[axis] || 0,
        ring(j)[axis] || 0,
        ring(j + 1)[axis] || 0,
        ring(j + 2)[axis] || 0,
        f,
      )
    }
    const a = 2 * Math.PI * u,
      y = sample(0),
      w = sample(1),
      back = sample(2),
      front = sample(3)
    const s = Math.sin(a)
    let x = -Math.cos(a) * w + sample(4),
      z = back + (front - back) * (s + 1) * 0.5
    const X = Math.abs(x)
    let dy = 0
    if (part === 'head' && s > 0) {
      const rabbit = kind === 0,
        dog = kind === 1
      const eyeX = rabbit ? 0.399 : dog ? 0.322 : 0.318
      const height = y - (rabbit ? 0.077 : dog ? 0.008 : -0.04) - (X - eyeX) * (rabbit ? 0.55 : 0.18)
      const socket = bell((X - eyeX) / 0.139) * bell(height / 0.126)
      const brow = bell((X - eyeX) / 0.18) * bell((height - 0.151) / 0.085)
      const pad =
        kind === 2
          ? bell((X - 0.136) / 0.15) * bell((y + 0.253) / 0.135)
          : bell((X - 0.182) / 0.19) * bell((y + 0.304) / 0.167)
      const philtrum = bell(X / 0.052) * bell((y + 0.409) / 0.114)
      z +=
        s *
        ((rabbit ? 0.029 : dog ? 0.038 : 0.021) * brow -
          0.057 * socket +
          (rabbit ? 0.137 : dog ? 0.067 : 0.098) * pad -
          0.042 * philtrum)
      if (rabbit) {
        z -= s * bell((y + 0.19) / 0.29) * (1 - bell(X / 0.32)) * 0.105
        x *= 1 - Math.min(1, s * 2.7) * 0.147 * bell((y - 0.038) / 0.159)
      } else
        z -= Math.min(1, s * 4) * bell((y + 0.34) / 0.214) * (dog ? 0.221 : 0.049) * (1 - bell(X / 0.299))
      x *= 1 - 0.057 * socket
      dy -= (rabbit ? 0.068 : 0.043) * pad * s
    }
    if (part === 'ear') {
      if ((kind === 0 && high) || (kind === 2 && !high) || (kind === 1 && high)) {
        z -= 0.124 * Math.max(0, s) ** 3 * bell((y - 0.22) / 0.287)
      } else if (kind !== 2) {
        x += 0.046 * Math.sin(a) * bell((y + 0.794) / 0.344)
      }
    }
    position.setXYZ(i, x, y + dy, z)
  }
  geo.computeVertexNormals()
  const n = geo.attributes.normal
  const { widthSegments: cols, heightSegments: rows } = geo.parameters
  for (let j = 0; j <= rows; j++) {
    const i = j * (cols + 1)
    if (j === 0 || j === rows) {
      for (let k = i; k <= i + cols; k++) n.setXYZ(k, 0, j === 0 ? 1 : -1, 0)
    } else {
      const avg = new T.Vector3()
        .fromBufferAttribute(n, i)
        .add(new T.Vector3().fromBufferAttribute(n, i + cols))
        .normalize()
      n.setXYZ(i, ...avg.toArray())
      n.setXYZ(i + cols, ...avg.toArray())
    }
  }
  return geo
}
