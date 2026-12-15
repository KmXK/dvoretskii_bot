import {
  CanvasTexture,
  CustomBlending,
  LinearFilter,
  Mesh,
  OneMinusSrcAlphaFactor,
  PlaneGeometry,
  ShaderMaterial,
  Vector2,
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

// Sample only the matching frame from the detector. A median over the
// knuckles tolerates a misplaced joint without learning the table colour.
export function handColour(points, rgba, width, height, towardsWrist) {
  const values = [[], [], []]
  for (const i of [1, 5, 9, 13, 17]) {
    const x = Math.floor(width * (points[i].x + (points[0].x - points[i].x) * towardsWrist))
    const y = Math.floor(height * (points[i].y + (points[0].y - points[i].y) * towardsWrist))
    if (x < 0 || y < 0 || x >= width || y >= height) continue
    for (let c = 0; c < 3; c++) values[c].push(rgba[4 * (y * width + x) + c])
  }
  if (values[0].length < 3) return null
  return values.map((channel) => channel.sort((a, b) => a - b)[Math.floor(channel.length / 2)] / 255)
}

// The alpha channel reserves space around the hand against depth noise.
// Green bounds the search and blue marks the interior of the palm.
// Keep only connected foreground, with a binary interior and a soft edge.
export function refineHand(region, rgba, width, height, palm, queue) {
  const r = palm[0] * 255,
    g = palm[1] * 255,
    b = palm[2] * 255
  const limit = Math.max(30, Math.min(56, (r + 2 * g + b) * 0.075))
  let end = 0
  for (let i = 0; i < region.length; i += 4) {
    region[i] = 0
    if (region[i + 1] < 128) continue
    const dr = rgba[i] - r,
      dg = rgba[i + 1] - g,
      db = rgba[i + 2] - b
    const delta = Math.abs(dr + 2 * dg + db) / 4
    if (delta > limit || Math.abs(dr - dg) > 32 || Math.abs(dg - db) > 30) continue
    if (region[i + 2] > 127 && delta < limit * 0.78) {
      queue[end++] = i
      region[i] = 255
    } else region[i] = 1
  }
  const stride = 4 * width
  function visit(i, j) {
    if (region[j] !== 1) return
    const jump =
      Math.abs(rgba[i] - rgba[j]) + Math.abs(rgba[i + 1] - rgba[j + 1]) + Math.abs(rgba[i + 2] - rgba[j + 2])
    if (jump > 54) return
    region[j] = 255
    queue[end++] = j
  }
  for (let next = 0; next < end; next++) {
    const i = queue[next]
    if (i % stride) visit(i, i - 4)
    if (i % stride !== stride - 4) visit(i, i + 4)
    if (i >= stride) visit(i, i - stride)
    if (i < (height - 1) * stride) visit(i, i + stride)
  }
  // Suppress single-pixel speckles and fill pinholes without blurring pets
  // outside the silhouette. Use a separate channel until all votes are in.
  const offsets = [-stride - 4, -stride, -stride + 4, -4, 0, 4, stride - 4, stride, stride + 4]
  for (let i = 0; i < region.length; i += 4) {
    if (!region[i + 3]) continue
    let votes = 0
    if (i < stride || i >= (height - 1) * stride || !(i % stride) || i % stride === stride - 4) {
      votes = region[i] === 255 ? 9 : 0
    } else {
      for (const offset of offsets) if (region[i + offset] === 255) votes++
    }
    region[i + 1] = votes >= 5 ? 255 : 0
  }
}

// In camera mode the player holds one hand over the board. Fill the gaps
// left by coarse depth, including when a fingertip nearly touches the table.
export function handMask(park) {
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  const texture = new CanvasTexture(canvas)
  texture.minFilter = LinearFilter
  texture.generateMipmaps = false
  const material = new ShaderMaterial({
    uniforms: {
      silhouette: { value: texture },
      motion: { value: new Vector2() },
    },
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
      uniform vec2 motion;
      varying vec2 screen;
      void main() {
        vec2 uvHand = screen - motion;
        if (any(lessThan(uvHand, vec2(0.))) || any(greaterThan(uvHand, vec2(1.)))) discard;
        float coverage = texture2D(silhouette, uvHand).g;
        gl_FragColor = vec4(0., 0., 0., coverage);
      }`,
  })
  const mesh = new Mesh(new PlaneGeometry(2, 2), material)
  mesh.frustumCulled = false
  mesh.visible = false
  mesh.renderOrder = 101
  park.add(mesh)
  let sample, previous, queue

  function capture(points, width, height, time, rgba) {
    const palm = handColour(points, rgba, width, height, 0.52)
    if (!palm || !draw(points, width, height)) return
    const region = ctx.getImageData(0, 0, width, height)
    refineHand(region.data, rgba, width, height, palm, queue)
    ctx.putImageData(region, 0, 0)
    texture.needsUpdate = true
    previous = sample?.width === width && sample.height === height ? sample : null
    sample = { points, width, height, time }
  }
  function draw(points, width, height) {
    if (!queue || canvas.width !== width || canvas.height !== height) {
      canvas.width = width
      canvas.height = height
      queue = new Uint32Array(width * height)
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
    // The outer guard never erases any pixels on its own.
    function outline(padding, colour) {
      ctx.fillStyle = ctx.strokeStyle = colour
      line(p[0], [x + 0.65 * dx, y + 0.65 * dy], 0.65 + padding)
      ctx.beginPath()
      ctx.moveTo(x + 0.19 * dy, y - 0.19 * dx)
      const side = (p[5][0] - x) * dy - (p[5][1] - y) * dx
      for (const i of side >= 0 ? [1, 2, 5, 9, 13, 17] : [17, 13, 9, 5, 2, 1]) ctx.lineTo(...p[i])
      ctx.lineTo(x - 0.19 * dy, y + 0.19 * dx)
      ctx.closePath()
      ctx.fill()
      ctx.lineWidth = (0.32 + padding) * size
      ctx.stroke()
      for (const base of [1, 5, 9, 13, 17]) {
        const thickness = base === 1 ? 1.22 : base === 17 ? 0.84 : 1
        for (let j = 0; j < 3; j++)
          line(p[base + j], p[base + j + 1], (0.27 - j * 0.032) * thickness + padding)
      }
    }
    outline(0.38, '#f00')
    outline(0.16, '#ff0')
    ctx.strokeStyle = '#fff'
    line(p[0], [x - 0.74 * dx, y - 0.74 * dy], 0.4)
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
    material.uniforms.motion.value.set(predicted[9].x - points[9].x, points[9].y - predicted[9].y)
    mesh.visible = true
    return texture
  }
  function dispose() {
    mesh.removeFromParent()
    texture.dispose()
    material.dispose()
    mesh.geometry.dispose()
  }
  return { capture, show, dispose }
}
