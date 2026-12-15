import {
  CanvasTexture,
  CustomBlending,
  LinearFilter,
  Mesh,
  OneMinusSrcAlphaFactor,
  PlaneGeometry,
  ShaderMaterial,
  ZeroFactor,
} from 'three'

// Extrapolate only over the age of the last camera frame. The knuckles
// anchor the motion so a noisy fingertip cannot distort the whole hand.
export function predictHand(current, previous, aspect, interval, age) {
  if (!previous || interval < 15 || interval > 140 || age <= 0) return current
  let dx = 0,
    dy = 0
  for (const i of [0, 5, 9, 13, 17]) {
    dx += (current[i].x - previous[i].x) / 5
    dy += (current[i].y - previous[i].y) / 5
  }
  const motion = Math.hypot(dx * aspect, dy)
  if (motion < 0.003 || motion > 0.18) return current
  const factor = Math.min(1.35, 0.045 / motion, Math.min(65, age) / interval) * 0.83
  return current.map(({ x, y }, i) => {
    const localX = x - previous[i].x - dx
    const localY = y - previous[i].y - dy
    const weight = Math.hypot(localX * aspect, localY) < 0.025 ? 0.4 : 0
    return { x: x + (dx + localX * weight) * factor, y: y + (dy + localY * weight) * factor }
  })
}

// In camera mode the player holds one hand over the board. Fill the gaps
// left by coarse depth, including when a fingertip nearly touches the table.
export function handMask(park) {
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  const texture = new CanvasTexture(canvas)
  texture.minFilter = LinearFilter
  texture.generateMipmaps = false
  const material = new ShaderMaterial({
    uniforms: { silhouette: { value: texture } },
    transparent: true,
    depthWrite: false,
    depthTest: false,
    blending: CustomBlending,
    blendSrc: ZeroFactor,
    blendDst: OneMinusSrcAlphaFactor,
    vertexShader: `
      varying vec2 screen;
      void main() {
        screen = uv;
        gl_Position = vec4(position.xy, 0., 1.);
      }`,
    fragmentShader: `
      uniform sampler2D silhouette;
      varying vec2 screen;
      void main() {
        float a = texture2D(silhouette, screen).a;
        gl_FragColor = vec4(0., 0., 0., a);
      }`,
  })
  const mesh = new Mesh(new PlaneGeometry(2, 2), material)
  mesh.frustumCulled = false
  mesh.visible = false
  mesh.renderOrder = 101
  park.add(mesh)
  let sample, previous

  function capture(points, width, height, time) {
    previous = sample?.width === width && sample.height === height ? sample : null
    sample = { points, width, height, time }
  }
  function draw(points, width, height) {
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width
      canvas.height = height
    }
    const p = points.map(({ x, y }) => [x * width, y * height])
    const span = (a, b) => Math.hypot(p[a][0] - p[b][0], p[a][1] - p[b][1])
    const size = Math.max(span(0, 9), span(5, 17))
    if (size < 0.035 * height) return false
    const [x, y] = p[0]
    const dx = x - p[9][0],
      dy = y - p[9][1]
    ctx.clearRect(0, 0, width, height)
    ctx.lineJoin = ctx.lineCap = 'round'

    function line(a, b, diameter) {
      ctx.beginPath()
      ctx.moveTo(...a)
      ctx.lineTo(...b)
      ctx.lineWidth = size * diameter
      ctx.stroke()
    }
    // Rounded heel, knuckles and short wrist, leaving the gaps between
    // separated fingers transparent. Each fingertip tapers independently.
    line(p[0], [x + 0.45 * dx, y + 0.45 * dy], 0.66)
    ctx.beginPath()
    ctx.moveTo(x + 0.24 * dy, y - 0.24 * dx)
    const side = (p[5][0] - x) * dy - (p[5][1] - y) * dx
    for (const i of side >= 0 ? [1, 2, 5, 9, 13, 17] : [17, 13, 9, 5, 2, 1]) ctx.lineTo(...p[i])
    ctx.lineTo(x - 0.24 * dy, y + 0.24 * dx)
    ctx.closePath()
    ctx.fill()
    ctx.lineWidth = 0.27 * size
    ctx.stroke()
    for (const base of [1, 5, 9, 13, 17]) {
      const thickness = base === 1 ? 1.22 : base === 17 ? 0.84 : 1
      for (let j = 0; j < 3; j++) line(p[base + j], p[base + j + 1], (0.27 - j * 0.032) * thickness)
    }
    texture.needsUpdate = true
    return true
  }
  function show(enabled, time) {
    mesh.visible = false
    if (!enabled || !sample || time - sample.time > 135) return
    const { points, width, height } = sample
    const predicted = predictHand(
      points,
      previous?.points,
      width / height,
      sample.time - previous?.time,
      time - sample.time,
    )
    mesh.visible = draw(predicted, width, height)
  }
  function dispose() {
    mesh.removeFromParent()
    texture.dispose()
    material.dispose()
    mesh.geometry.dispose()
  }
  return { capture, show, dispose }
}
