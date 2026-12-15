import * as T from 'three'
import { eyelids } from './expression'
import { dirt, fibres, furMaterial } from './fur'
import { bodyGeometry } from './walkers'
import { heads, earShape, surface } from './shapes'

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
  const m = mesh(
    parent,
    geometry('oval', () => new T.SphereGeometry(1, 16, 12)),
    mat,
    x,
    y,
    z,
  )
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
  if (id === 4) {
    oval(item, '#b390df', 0, 0, 0, 0.26, 0.26, 0.26)
    for (let i = 0; i < 10; i++) {
      const strand = mesh(
        item,
        new T.TorusGeometry(0.257, 0.014, 6, 36),
        new T.MeshPhongMaterial({ color: '#edc7ff' }),
        0,
        0,
        0,
      )
      strand.rotation.set(i * 0.42, i * 0.16, 0)
    }
  }
  if (id === 5) {
    oval(item, '#99afcf', 0, 0, 0, 0.32, 0.2, 0.21)
    for (const side of [-1, 1]) {
      oval(item, '#ffb4bc', -0.15, 0.18, side * 0.12, 0.094, 0.12, 0.08)
      oval(item, '#483042', -0.223, 0.049, side * 0.147, 0.028, 0.032, 0.03)
    }
    oval(item, '#ff889a', -0.319, 0, 0, 0.052, 0.04, 0.05)
    oval(item, '#eb9cac', 0.39, 0, -0.05, 0.17, 0.025, 0.025).rotation.y = 0.4
  }
  if (id === 6) {
    for (const [i, c] of ['#ee7a85', '#ffb04e', '#ffde77', '#83cec0', '#9392db'].entries()) {
      const radius = 0.32 - i * 0.047
      oval(item, c, 0, i * 0.123 - 0.15, 0, radius, 0.091, radius)
    }
    oval(item, '#ffe9b8', 0, 0.46, 0, 0.077, 0.077, 0.077)
  }
  return item
}

export function supper(parent, kind) {
  const dish = group(parent, 0, 0.12, kind === 0 ? 1.83 : 1.55)
  shadow(dish, 0, 0, 1.15, 0.84).position.y = -0.095
  oval(dish, '#ef9385', 0, 0, 0, 0.421, 0.163, 0.34)
  oval(dish, '#fff0cc', 0, 0.09, 0, 0.422, 0.073, 0.34)
  const food = group(dish, 0, 0.14, 0)
  for (let i = 0; i < 15; i++) {
    const r = 0.063 * Math.sqrt(i)
    oval(
      food,
      kind === 0 ? (i % 2 ? '#96bf53' : '#ff9645') : kind === 1 ? '#995831' : '#ef8968',
      r * Math.sin(i * 2.4),
      0.088 - r * 0.23,
      r * Math.cos(i * 2.4),
      0.072,
      0.066,
      kind === 0 ? 0.108 : 0.068,
    )
  }
  return food
}
function shadow(parent, x = 0, z = 0, w = 3.1, d = 3.8) {
  const geo = new T.PlaneGeometry(w, d)
  const mat = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: { contact: { value: 1 } },
    vertexShader: `varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `uniform float contact;varying vec2 v;void main(){float r=length(v-.5)*2.;
    gl_FragColor=vec4(.31,.14,.066,.46*contact*(1.-smoothstep(.2,.94,r)));}`,
  })
  const m = mesh(parent, geo, mat, x, 0.018, z)
  m.rotation.x = -Math.PI / 2
  return m
}

function eye(head, face, s, kind, small) {
  const rabbit = kind === 0,
    dog = kind === 1
  const x = s * [0.39, 0.323, 0.318][kind],
    y = rabbit ? 0.079 : dog ? 0.008 : -0.04
  const cast = new T.Raycaster(new T.Vector3(x, y, 2), new T.Vector3(0, 0, -1))
  const contact = cast.intersectObject(face, false)[0]
  const socket = group(head, x, y, contact.point.z)
  socket.rotation.order = 'YXZ'
  socket.rotation.y = s * (rabbit ? 1.555 : dog ? 0.493 : 0.344)
  socket.rotation.z = s * (rabbit ? 0.175 : 0.12)
  const open = group(socket, 0, 0, rabbit ? -0.036 : dog ? 0 : 0.014)
  const w = rabbit ? 0.073 : dog ? 0.124 : 0.153,
    h = rabbit ? 0.094 : dog ? 0.125 : 0.151
  oval(open, '#321f1b', 0, 0, -0.013, w * 1.1, h * 1.08, 0.048)
  oval(open, rabbit ? '#1c1010' : dog ? '#774328' : '#84603e', 0, 0, 0.001, w, h, 0.051, 0.035)
  const gaze = rabbit ? open : group(open)
  if (!rabbit) oval(gaze, '#170f11', 0, 0.009, 0.018, dog ? 0.097 : 0.114, dog ? 0.104 : 0.125, 0.046, 0.048)
  if (!small || kind === 2) {
    oval(
      gaze,
      rabbit ? '#fff2db' : '#fff4de',
      -0.032,
      0.033,
      rabbit ? 0.05 : 0.062,
      rabbit ? 0.008 : small ? 0.032 : 0.026,
      rabbit ? 0.007 : small ? 0.031 : 0.024,
      0.004,
      -1,
    )
    if (!rabbit && !small) oval(gaze, '#e5bf96', 0.038, -0.05, 0.053, 0.009, 0.009, 0.005, -1)
  }
  const closed = line(
    socket,
    '#492d22',
    [
      [-w, 0.002, rabbit ? -0.004 : 0.026],
      [0, rabbit ? -0.021 : 0.038, 0.031],
      [w, 0.005, rabbit ? 0 : 0.026],
    ],
    rabbit ? 0.005 : dog ? 0.012 : 0.009,
  )
  return (blink, look) => {
    if (!rabbit) {
      gaze.position.x = (dog ? 0.013 : 0.009) * look - s * (dog ? 0.014 : 0.008)
      open.position.y = 0.019 * blink
    }
    open.scale.y = Math.max(0.015, 1 - blink)
    open.visible = blink < 0.89
    closed.visible = !open.visible
  }
}

function muzzle(head, face, kind, small) {
  const rabbit = kind === 0,
    dog = kind === 1
  const y = [-0.274, -0.247, -0.201][kind]
  const ray = new T.Raycaster(new T.Vector3(0, y, 2), new T.Vector3(0, 0, -1))
  const z = ray.intersectObject(face, false)[0].point.z
  const nose = group(head, 0, y, z)
  if (!rabbit) {
    const snout = oval(
      nose,
      dog ? '#302221' : '#bf706d',
      0,
      0,
      0.02,
      dog ? 0.135 : 0.073,
      dog ? 0.091 : 0.048,
      dog ? 0.089 : 0.046,
      0.057,
    )
    snout.geometry = snout.geometry.clone()
    snout.geometry.userData.template = false
    const v = snout.geometry.attributes.position
    for (let i = 0; i < v.count; i++) v.setX(i, v.getX(i) * (1 + 0.4 * v.getY(i)))
    if (dog && !small)
      for (const s of [-1, 1]) oval(nose, '#170e0e', s * 0.076, 0.012, 0.09, 0.028, 0.017, 0.016)
  }
  // Drape the lip along the muzzle, including the raised cheek pads.
  const lip = (x, dy) => {
    ray.ray.origin.set(x, y + dy, 2)
    return [x, dy, ray.intersectObject(face, false)[0].point.z - z + (dog ? 0.018 : 0.011)]
  }
  const corner = dog ? -0.145 : -0.077
  if (!rabbit) line(nose, '#583333', [lip(0, -0.02), lip(0, corner * 0.6), lip(0, corner)], 0.008)
  for (const s of [-1, 1]) {
    if (!rabbit)
      line(
        nose,
        dog ? '#63332a' : '#884d3d',
        [
          lip(0, corner),
          lip(s * 0.049, corner - (dog ? 0.026 : 0.014)),
          lip(s * (dog ? 0.098 : 0.081), corner - (dog ? 0.031 : 0.015)),
          lip(s * (dog ? 0.163 : 0.12), corner + 0.004),
        ],
        dog ? 0.011 : 0.006,
      )
    if (kind === 2 && !small)
      for (let j = 0; j < 3; j++)
        line(
          head,
          '#e7d5be',
          [
            [s * 0.175, -0.219 - j * 0.04, 0.74],
            [s * 0.43, -0.18 - j * 0.063, 0.71],
            [s * (0.79 - 0.056 * j), -0.18 - j * 0.111, 0.608],
          ],
          0.0026,
        )
  }
  const tongue = dog ? oval(nose, '#ed8988', ...lip(0, corner), 0.076, 0.096, 0.034) : null
  let pant = 0
  return (t, happy, dt) => {
    nose.position.y = y + 0.006 * Math.sin(t * 13) * (0.5 + 0.5 * Math.sin(t * 3))
    if (tongue) {
      pant += (Number(happy) - pant) * (1 - Math.exp(-dt * 12))
      tongue.visible = pant > 0.12
      tongue.scale.y = 0.092 * pant
      tongue.position.y = corner - (0.089 - 0.007 * Math.sin(t * 13)) * pant
    }
  }
}

// Reuse the sculpt in the editor and between care sessions. Fur and skin
// share the UV map, so both react to the same wipe even on curved ears.
const templates = new Map()
function geometry(id, build) {
  if (!templates.has(id)) {
    const geo = build()
    geo.userData.template = true
    templates.set(id, geo)
  }
  return templates.get(id)
}

function bowOn(head, face, pet) {
  if (pet.bow) {
    // Raycast in the same local space as the eyes, before posing the head.
    const x = pet.ears ? 0.296 : 0.314
    const y = [0.388, 0.369, 0.337][pet.kind]
    const hit = new T.Raycaster(new T.Vector3(x, y, 2), new T.Vector3(0, 0, -1)).intersectObject(
      face,
      false,
    )[0]
    if (!hit) return
    const bow = group(head)
    const normal = hit.normal.clone().normalize()
    bow.position.copy(hit.point).addScaledVector(normal, 0.063)
    bow.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), normal)
    bow.rotateZ(-0.13)
    for (const s of [-1, 1])
      oval(bow, bows[pet.bow], s * 0.108, 0, 0, 0.103, 0.119, 0.074).rotation.z = s * 0.4
    oval(bow, '#ffe7ac', 0, 0, 0.055, 0.073, 0.073, 0.066)
  }
}

export function createPet(parent, pet, dirty = false, small = false) {
  const kind = pet.kind,
    rabbit = kind === 0,
    dog = kind === 1,
    cat = kind === 2,
    tall = !!pet.ears
  const root = group(parent),
    pose = group(root)
  const hairs = [],
    parts = [],
    ears = [],
    eyes = [],
    pawShadows = []
  function fur(g, part, profile, x = 0, y = 0, z = 0, style = '') {
    const key = [kind, part, style, small].join('.')
    const skin = geometry(key, () =>
      part === 'body' ? bodyGeometry(small && dog ? 3 : kind) : surface(profile, part, kind, small, tall),
    )
    const mask = dirt(part, dirty, skin)
    const m = mesh(g, skin, furMaterial(pet, part, mask), x, y, z)
    if (!small) {
      const hair = geometry(key + '.hair', () => fibres(skin, part))
      hairs.push(mesh(m, hair, furMaterial(pet, part, mask, 1), 0, 0, 0))
    }
    m.userData = { mask, part }
    parts.push(m)
    return m
  }
  shadow(root, 0, -0.13, rabbit ? 3 : 2.55, 3.98)
  const body = fur(pose, 'body')
  const baseHeight = [1.268, 1.827, 1.846][kind]
  const head = group(pose, 0, baseHeight, [0.865, 0.511, 0.729][kind])
  if (rabbit) head.scale.set(0.966, 1.014, 0.918)
  if (dog) head.scale.set(0.938, 0.973, 0.892)
  if (cat) head.scale.set(0.884, 0.938, 0.829)
  const face = fur(head, 'head', heads[kind])
  const sniff = muzzle(head, face, kind, small)
  for (const s of [-1, 1]) {
    eyes.push(eye(head, face, s, kind, small))
    const attach = group(
      head,
      s * (rabbit ? (tall ? 0.419 : 0.397) : dog && !tall ? 0.501 : 0.402),
      rabbit && !tall ? 0.393 : dog && !tall ? 0.352 : 0.391,
      0,
    )
    const ear = fur(attach, 'ear', earShape(kind, tall), 0, 0, 0, pet.ears)
    ear.scale.x = s
    if (rabbit && !tall) {
      ear.scale.y = 0.994
      ear.scale.z = 1.065
      ear.position.z = 0.073
    }
    ears.push(attach)
    if (!small) {
      pawShadows.push(
        shadow(root, s * [0.314, 0.344, 0.284][kind], [0.949, 0.584, 0.532][kind], 0.82, 0.94),
        shadow(root, s * [0.626, 0.558, 0.298][kind], [-0.477, -0.263, -0.766][kind], 0.86, 1.21),
      )
    }
  }
  if (rabbit) {
    const puff = fur(
      pose,
      'tail',
      [
        [0.196, 0, 0, 0],
        [0.13, 0.14, -0.132, 0.131],
        [-0.021, 0.177, -0.191, 0.16],
        [-0.152, 0.125, -0.126, 0.103],
        [-0.189, 0, 0, 0],
      ],
      0,
      0.339,
      -1.392,
    )
    puff.rotation.x = -0.45
  }
  bowOn(head, face, pet)
  const coatLayers = [body, ...body.children]
  const cheeks = [face, ...face.children]
  const flaps = ears.map((pivot) => {
    const ear = pivot.children[0]
    return [ear, ...ear.children]
  })
  let earSide = 0,
    lean = 0,
    touchedUntil = 0
  function stroke(mesh, time) {
    if (!rabbit || tall) return
    if (mesh.userData.part === 'ear') {
      earSide = Math.sign(mesh.scale.x)
      touchedUntil = time + 0.24
    }
  }
  // After the reward hop the head tilts first, then the loose ear follows.
  let landing = Infinity
  function celebrate(at) {
    landing = at
  }
  function tilt(age) {
    return T.MathUtils.smoothstep(age, 0.29, 1.08) * (1 - T.MathUtils.smoothstep(age, 1.15, 2.09))
  }
  let affection = 0,
    relaxed = 0
  function animate(t, love = 0, secret = 0, step = 0, jump = 0, dt = 0.033, lift = 0, turning = 0) {
    affection += (love - affection) * (1 - Math.exp(-dt * 12))
    // The tips of the ears follow the head with a short delay.
    relaxed += (affection - relaxed) * (1 - Math.exp(-dt * 7))
    const blink = Math.max(affection, eyelids(t, kind))
    const look = Math.tanh(2.4 * Math.sin(t * (cat ? 1.38 : 1.08) + kind)) * (1 - affection)
    const listen = Math.max(0, Math.cos(t * (cat ? 1.32 : 1.05) - kind)) ** 4 * (1 - affection)
    const breathing = Math.sin(t * 2.7)
    const age = t - landing
    const curious = tilt(age)
    const attentive = T.MathUtils.smoothstep(age, 0.18, 1.05)
    const upright = T.MathUtils.smoothstep(age, -0.46, 0) * (1 - T.MathUtils.smoothstep(age, 0.26, 1.1))
    const settle = age > 0 && age < 0.3 ? Math.sin((age * Math.PI) / 0.3) ** 2 : 0
    const pressure = earSide * T.MathUtils.smoothstep(touchedUntil - t, 0, 0.2)
    lean += (pressure - lean) * (1 - Math.exp(-dt * 9))
    if (rabbit) {
      const twitch =
        Math.sin(17 * t + 0.55 * Math.sin(t * 5)) * (0.5 + 0.5 * Math.sin(3.2 * t)) * (1 - 0.64 * affection)
      for (const layer of cheeks) {
        const u = layer.material.uniforms
        u.sniff.value = twitch
        u.lids.value = blink
      }
    }
    for (const patch of pawShadows) patch.material.uniforms.contact.value = 1 - jump * 0.88
    pose.position.y = jump * 0.282 + (rabbit ? 0.166 * Math.max(0, lift) ** 2 : 0)
    body.scale.y = 1 + 0.009 * breathing + (rabbit ? 0 : 0.021 * step ** 2)
    head.rotation.z = 0.022 * Math.sin(t * 1.76) + affection * 0.054 - 0.025 * turning + 0.094 * lean
    head.rotation.x =
      (rabbit ? 0.048 : -0.023) + 0.021 * Math.sin(t * 2.72) + affection * (rabbit ? 0.171 : 0.133)
    head.rotation.y =
      (rabbit ? 0.092 : 0.059) * Math.sin(t * 1.24) + 0.118 * secret + 0.084 * turning + 0.135 * lean
    if (rabbit) {
      body.scale.y += 0.12 * upright - 0.044 * settle
      head.rotation.z += 0.213 * curious
      head.rotation.x -= 0.152 * attentive + 0.257 * upright
      head.rotation.y = T.MathUtils.lerp(T.MathUtils.lerp(head.rotation.y, 0.137, upright), -0.247, curious)
      head.position.z = 0.865 + 0.051 * affection
    } else {
      head.rotation.z += (dog ? 0.161 : -0.077) * listen
      head.rotation.y += 0.086 * look
      head.rotation.x += (cat ? 0.057 : 0.023) * blink - 0.041 * listen
    }
    head.position.y = baseHeight - (rabbit ? 0.13 : 0.061) * affection + 0.015 * breathing + 0.029 * step ** 2
    head.position.y += 0.28 * upright - 0.069 * settle + 0.152 * attentive
    sniff(t, affection > 0.3 || jump > 0.1 || Math.sin(1.7 * t) > 0.485, dt)
    for (const m of coatLayers) {
      const u = m.material.uniforms
      u.stepSize.value = step
      u.liftPhase.value = lift
      u.turn.value = turning
      u.time.value = t
      u.secret.value = secret
    }
    for (const [i, s] of [-1, 1].entries()) {
      eyes[i](blink, look)
      const lop = rabbit && !tall
      const swing = lop ? 0.049 : 0.025
      const flick = lop ? (1 - curious) * Math.max(0, Math.sin(t * 0.91 + i * 3.1)) ** 38 : 0
      const earFollow = lop && s > 0 ? tilt(age - 0.085) : 0
      const liftEar = Math.max(0, s * lean) + 1.17 * earFollow
      if (lop)
        for (const layer of flaps[i])
          layer.material.uniforms.curl.value =
            0.39 * flick + 0.215 * relaxed + 0.51 * Math.max(0, s * lean) + 1.36 * earFollow
      ears[i].rotation.z =
        s *
          (swing * Math.sin(t * 2.5 + i * 2.75) +
            (lop
              ? 0.078 + 0.19 * flick + relaxed ** 2 * 0.203 + 0.058 * liftEar - (s < 0 ? 0.109 * curious : 0)
              : affection * (tall ? -0.21 : 0.239)) +
            jump * (lop ? 0.177 : 0.286) +
            step * (rabbit ? 0.122 : 0.053)) -
        turning * 0.024
      if (!rabbit) {
        const twitch = Math.max(0, Math.sin(t * 2.09 + i * 1.79)) ** 22
        ears[i].rotation.y = -0.139 * look + s * (cat ? 0.248 : 0.098) * twitch
        ears[i].rotation.z += s * ((cat ? 0.081 : 0.046) * twitch + 0.065 * listen)
      }
      if (lop) ears[i].rotation.y = s * (-0.23 * liftEar + 0.075 * relaxed)
      ears[i].rotation.x =
        0.045 * Math.sin(t * 3.1 + i) +
        0.14 * secret -
        0.065 * lift -
        (lop ? 0.272 * relaxed + 0.079 * flick + (s < 0 ? 0.334 * curious : 0) : 0)
    }
  }
  animate(0)
  function furDetail(full) {
    // The base shader keeps the grain, markings and every wash mask.
    for (const layer of hairs) layer.visible = full
  }
  function finishCoat(ratio) {
    for (const layer of [...parts, ...hairs])
      layer.material.uniforms.finish.value = T.MathUtils.smoothstep(ratio, 0, 1)
  }
  return { kind, root, parts, animate, head, furDetail, stroke, finishCoat, celebrate }
}

export function dispose(root) {
  root.traverse((m) => {
    if (!m.geometry?.userData.template) m.geometry?.dispose()
    m.material?.uniforms?.dirt?.value.dispose()
    m.material?.map?.dispose()
    m.material?.dispose()
  })
  root.removeFromParent()
}
