import * as T from 'three'
import { dirt, fibres, furMaterial } from './fur'

const TAU = Math.PI * 2
export const rugs = ['#eaa17f', '#96beaf', '#e3b1c1', '#bba8da', '#8fbede', '#efbe70']
export const bows = ['', '#ed6875', '#71bfb0', '#8e81d5', '#f4ab34']
function group(parent, x = 0, y = 0, z = 0) {
  const g = new T.Group()
  parent.add(g)
  g.position.set(x, y, z)
  return g
}
function mesh(parent, geo, mat, x, y, z) {
  const m = new T.Mesh(geo, mat)
  m.position.set(x, y, z)
  parent.add(m)
  return m
}
function oval(parent, color, x, y, z, w, h, d, shine = 0) {
  const mat =
    shine === -1
      ? new T.MeshBasicMaterial({ color })
      : new T.MeshPhongMaterial({ color, shininess: 35, specular: new T.Color(shine, shine, shine) })
  const m = mesh(parent, new T.SphereGeometry(1, 24, 16), mat, x, y, z)
  m.scale.set(w, h, d)
  return m
}
function line(parent, color, points, width) {
  const curve = new T.CatmullRomCurve3(points.map(([x, y, z]) => new T.Vector3(x, y, z)))
  return mesh(
    parent,
    new T.TubeGeometry(curve, 20, width, 7, false),
    new T.MeshBasicMaterial({ color }),
    0,
    0,
    0,
  )
}

export function rug(parent, id) {
  const mat = group(parent, 0, -0.045, 0)
  oval(mat, rugs[id], 0, 0, 0, 2.4, 0.05, 1.98)
  oval(mat, '#fff2dc', 0, 0.01, 0, 2.23, 0.05, 1.81)
  for (const s of [-1, 1]) {
    for (let j = 0; j < 3; j++) {
      const flower = group(mat, s * (1.56 - 0.34 * j), 0.06, 0.71 + 0.3 * j)
      for (let i = 0; i < 5; i++) {
        const a = (i / 5) * TAU
        oval(flower, rugs[id], Math.cos(a) * 0.078, 0, Math.sin(a) * 0.078, 0.058, 0.01, 0.058)
      }
      oval(flower, '#ffb544', 0, 0.01, 0, 0.052, 0.014, 0.052)
    }
  }
  return mat
}
export function toy(parent, id) {
  const item = group(parent, 1.373, 0.234, -1.23)
  if (id) shadow(item, 0, 0, 0.83, 0.83).position.y = -0.15
  if (id === 1) {
    oval(item, '#f78078', 0, 0, 0, 0.265, 0.265, 0.265, 0.17)
    oval(item, '#fff3d4', 0, 0, 0, 0.272, 0.086, 0.272).rotation.z = 0.34
  }
  if (id === 2) {
    oval(item, '#ff9b42', 0, 0, 0, 0.18, 0.18, 0.4).rotation.y = -0.7
    for (let i = -1; i <= 1; i++)
      oval(item, '#7eb960', 0.34 + i * 0.09, 0.065, -0.36, 0.091, 0.087, 0.2).rotation.y = -0.66 - i * 0.4
  }
  if (id === 3) {
    oval(item, '#ffcf53', 0, 0, 0, 0.3, 0.2, 0.26)
    oval(item, '#ffda56', -0.12, 0.2, 0.06, 0.21, 0.21, 0.21)
    oval(item, '#f78238', -0.24, 0.16, 0.22, 0.14, 0.057, 0.12)
    oval(item, '#453333', -0.125, 0.25, 0.26, 0.034, 0.045, 0.03)
  }
  return item
}
function shadow(parent, x = 0, z = 0, w = 3.1, d = 3.8) {
  const geo = new T.PlaneGeometry(w, d)
  const mat = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    vertexShader: `varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `varying vec2 v;void main(){float r=length(v-.5)*2.;
    gl_FragColor=vec4(.31,.14,.066,.46*(1.-smoothstep(.2,.94,r)));}`,
  })
  const m = mesh(parent, geo, mat, x, 0.068, z)
  m.rotation.x = -Math.PI / 2
  return m
}

export function createPet(parent, pet, dirty = false, small = false) {
  const root = group(parent),
    pose = group(root),
    head = group(pose, 0, 1.47, 0.36)
  const dog = pet.kind === 1,
    cat = pet.kind === 2,
    tall = pet.ears === 1
  const parts = [],
    ears = [],
    eyes = [],
    feet = []
  shadow(root)
  function fur(g, part, x, y, z, w, h, d, point = false) {
    const mask = dirt(part, dirty),
      geo = new T.SphereGeometry(1, small ? 24 : 48, small ? 16 : 32)
    if (point) {
      const pos = geo.attributes.position
      for (let j = 0; j < pos.count; j++) pos.setX(j, pos.getX(j) * (1 - 0.62 * pos.getY(j)))
    }
    const ball = mesh(g, geo, furMaterial(pet.coat, part, mask), x, y, z)
    ball.scale.set(w, h, d)
    if (!small && !point) {
      const count = part === 'head' ? 12500 : part === 'body' ? 7000 : 1800
      mesh(ball, fibres(count), furMaterial(pet.coat, part, mask, 1), 0, 0, 0)
    }
    ball.userData = { mask, part }
    parts.push(ball)
    return ball
  }
  fur(pose, 'body', 0, 0.79, -0.29, 0.82, 0.77, 0.94)
  const tail = group(pose, 0, 0.71, -1.03)
  if (cat || dog) {
    const len = cat ? 7 : 4
    for (let i = 0; i < len; i++) {
      const a = (i / len) * 1.72
      fur(
        tail,
        'tail',
        0.1 + 0.82 * Math.sin(a),
        0.84 * (1 - Math.cos(a)),
        -0.12 - i * 0.032,
        0.17,
        0.184,
        0.17,
      )
    }
  } else fur(tail, 'tail', 0, 0, -0.17, 0.31, 0.32, 0.32)
  fur(head, 'head', 0, 0, 0, 0.956, 0.817, 0.811)
  for (const s of [-1, 1]) {
    shadow(root, s * 0.36, 0.51, 0.85, 1.1)
    shadow(root, s * 0.61, -0.364, 0.97, 1.32)
    fur(pose, 'foot', s * 0.59, 0.256, -0.364, 0.33, 0.31, 0.457)
    const foot = fur(pose, 'foot', s * 0.358, 0.227, 0.478, 0.253, 0.227, 0.397)
    feet.push(foot)
    for (const offset of [-0.26, 0.26]) {
      line(
        foot,
        '#d7b398',
        [
          [offset, -0.13, 0.955],
          [offset, 0.015, 0.969],
          [offset, 0.13, 0.952],
        ],
        0.021,
      )
    }
    const ear = group(
      head,
      s * (cat ? 0.575 : tall ? 0.427 : 0.737),
      cat ? 0.48 : tall ? 0.61 : 0.393,
      -0.052,
    )
    ears.push(ear)
    if (cat || (dog && tall)) {
      fur(ear, 'ear', 0, 0.14, 0, 0.31, cat && tall ? 0.325 : 0.49, 0.2, true).rotation.x =
        cat && tall ? 0.86 : 0.095
    } else if (tall) {
      fur(ear, 'ear', 0, 0.487, 0, 0.245, 0.663, 0.16)
    } else {
      fur(ear, 'ear', s * 0.2, dog ? -0.315 : -0.42, 0.09, dog ? 0.312 : 0.267, dog ? 0.618 : 0.815, 0.271)
    }
    const eye = group(head, s * 0.421, 0.034, 0.725)
    eye.rotation.y = s * 0.34
    const open = group(eye)
    oval(open, '#402735', 0, 0, 0, 0.133, 0.16, 0.077, 0.18)
    oval(open, '#a56740', 0, -0.032, 0.021, 0.119, 0.122, 0.064)
    oval(open, '#281d27', 0, 0.016, 0.034, 0.111, 0.123, 0.064)
    oval(open, '#fffef1', -0.04, 0.075, 0.096, 0.043, 0.046, 0.017, -1)
    oval(open, '#fff8dd', 0.047, -0.043, 0.093, 0.017, 0.017, 0.01, -1)
    const closed = line(
      eye,
      '#492d34',
      [
        [-0.116, -0.02, 0.04],
        [0, 0.027, 0.059],
        [0.116, -0.02, 0.04],
      ],
      0.019,
    )
    eyes.push({ open, closed })
    oval(head, '#fff1dd', s * 0.116, -0.146, 0.746, 0.188, 0.14, 0.123)
    line(
      head,
      '#653934',
      [
        [0, -0.144, 0.88],
        [s * 0.063, -0.193, 0.878],
        [s * 0.127, -0.172, 0.871],
      ],
      0.0125,
    )
    if (cat)
      for (let j = 0; j < 2; j++) {
        line(
          head,
          '#805343',
          [
            [s * 0.55, -0.155 - j * 0.06, 0.652],
            [s * 0.79, -0.144 - j * 0.081, 0.577],
            [s * 0.99, -0.102 - j * 0.15, 0.42],
          ],
          0.007,
        )
      }
    if (dog) oval(head, '#ffe0ba', s * 0.44, 0.296, 0.621, 0.113, 0.052, 0.062).rotation.z = s * 0.16
  }
  oval(
    head,
    dog ? '#412936' : '#ba6362',
    0,
    -0.094,
    0.865,
    dog ? 0.128 : 0.084,
    dog ? 0.086 : 0.056,
    0.057,
    0.25,
  )
  oval(head, '#ffded9', -0.02, -0.071, 0.914, 0.025, 0.01, 0.008)
  const tongue = oval(head, '#ff8294', 0, -0.223, 0.856, 0.078, 0.099, 0.037)
  if (pet.bow) {
    const bow = group(head, 0.54, 0.548, 0.469)
    bow.rotation.z = -0.42
    for (const s of [-1, 1])
      oval(bow, bows[pet.bow], s * 0.127, 0, 0, 0.126, 0.131, 0.079).rotation.z = s * 0.4
    oval(bow, '#ffe7ac', 0, 0, 0.055, 0.086, 0.086, 0.076)
  }
  function animate(t, love = 0, secret = 0, step = 0, jump = 0) {
    const sleep = love > 0.38 || Math.sin(t * 2.35) > 0.992
    pose.position.y = jump * 0.34 + Math.abs(step) * 0.083
    pose.scale.y = 1 + 0.014 * Math.sin(3 * t)
    head.rotation.z = 0.051 * Math.sin(t * 1.6) + love * 0.136
    head.rotation.x = -0.158 + 0.04 * Math.sin(t * 2.72) - love * 0.14
    head.rotation.y = 0.076 * Math.sin(t * 1.29)
    head.position.y = 1.47 + 0.028 * Math.sin(t * 2.5)
    pose.rotation.z = cat ? secret * 0.22 : dog ? -0.1 * secret : secret * 0.36
    tongue.visible = dog && (love > 0.1 || jump > 0.1 || Math.sin(2 * t) > 0.42)
    tail.rotation.z = (dog ? 0.66 : 0.14) * Math.sin(t * (dog ? 12 : 3)) + (cat ? -0.21 : 0.29)
    for (const [i, s] of [-1, 1].entries()) {
      const { open, closed } = eyes[i]
      open.visible = !sleep
      closed.visible = sleep
      ears[i].rotation.z =
        s * ((tall || cat ? -0.29 : 0.204) + 0.052 * Math.sin(3 * t + i) + love * 0.29 + jump * 0.35)
      ears[i].rotation.x = 0.075 * Math.sin(t * 4 + i) + secret * 0.21
      feet[i].position.y =
        0.227 +
        Math.max(0, step * s) * 0.14 +
        (dog && i === 1 ? 0.49 : cat ? 0.09 * (1 + s * Math.sin(13 * t)) : 0) * secret
      feet[i].position.z = 0.478 + 0.1 * s * step + 0.23 * secret
    }
  }
  animate(0)
  return { root, parts, animate, head }
}

export function dispose(root) {
  root.traverse((m) => {
    m.geometry?.dispose()
    m.material?.dispose()
    m.userData.mask?.texture.dispose()
  })
  root.removeFromParent()
}
