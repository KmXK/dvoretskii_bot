import {
  CustomBlending,
  DataTexture,
  DataUtils,
  HalfFloatType,
  LinearFilter,
  Matrix4,
  Mesh,
  OneMinusSrcAlphaFactor,
  PlaneGeometry,
  RGFormat,
  ShaderMaterial,
  Vector3,
  ZeroFactor,
} from 'three'

// Depth pixels can be rotated and cropped relative to the camera. Compute the
// vertical component of a metre-long step along camera -Z at three pixel centres.
// For a perspective view this varies linearly over the entire depth image.
function heightSlopes(view, depthUV, width, height) {
  const viewUV = depthUV.clone().invert()
  const unproject = new Matrix4().fromArray(view.projectionMatrix).invert()
  const m = view.transform.matrix
  const p = new Vector3()
  function slope(x, y) {
    p.set(x / width, y / height, 0).applyMatrix4(viewUV)
    p.set(p.x * 2 - 1, 1 - p.y * 2, 0).applyMatrix4(unproject)
    return (m[1] * p.x + m[5] * p.y + m[9] * p.z) / -p.z
  }
  const start = slope(0.5, 0.5)
  return {
    start,
    dx: (slope(width + 0.5, 0.5) - start) / width,
    dy: (slope(0.5, height + 0.5) - start) / height,
  }
}

function depthFilter(width, height) {
  const size = width * height
  const candidates = new Float32Array(size)
  const previous = new Float32Array(size)
  const result = new Float32Array(size)
  const offsets = [-width - 1, -width, -width + 1, -1, 1, width - 1, width, width + 1]

  function update(view, depthUV, samples, meters, lawnY) {
    const { start, dx, dy } = heightSlopes(view, depthUV, width, height)
    const cameraY = view.transform.matrix[13] - lawnY
    // Keep a margin above the grass for errors in the table pose and depth.
    // Once confirmed, tolerate smaller fluctuations around the cut-off.
    for (let y = 0, i = 0; y < height; y++) {
      let slope = start + y * dy
      for (let x = 0; x < width; x++, i++, slope += dx) {
        const d = samples[i] * meters
        const margin = (result[i] ? 0.03 : 0.045) + 0.012 * d
        candidates[i] = d > 0 && cameraY + slope * d > margin ? d : 0
      }
    }
    for (let i = 0; i < size; i++) {
      const d = candidates[i]
      let next = 0
      if (d && i >= width && i < size - width && i % width !== 0 && i % width !== width - 1) {
        let count = 1,
          sum = d
        for (const offset of offsets) {
          const other = candidates[i + offset]
          if (other && Math.abs(other - d) < 0.04) {
            sum += other
            count++
          }
        }
        if (count >= 5) next = sum / count
      }
      // A one-frame spike never punches a hole. Keep confirmed surfaces for
      // one missed sample, then release them without a long trail behind a hand.
      const last = previous[i]
      if (next && last && Math.abs(next - last) < 0.06) {
        result[i] = Math.abs(result[i] - next) < 0.02 ? (result[i] + next) / 2 : next
      } else if (!last || next) result[i] = 0
      previous[i] = next
    }
  }
  function reset() {
    previous.fill(0)
    result.fill(0)
  }
  return { result, update, reset }
}

// Draw last, fading the premultiplied park colour and alpha together. The
// normal depth test protects any virtual geometry in front of the real object.
export function depthMask(park, eye) {
  const uniforms = {
    image: { value: null },
    handRegion: { value: null },
    hasHand: { value: false },
    depthUV: { value: new Matrix4() },
    projection: { value: new Matrix4() },
  }
  const material = new ShaderMaterial({
    uniforms,
    transparent: true,
    depthWrite: false,
    blending: CustomBlending,
    blendSrc: ZeroFactor,
    blendDst: OneMinusSrcAlphaFactor,
    vertexShader: `
      uniform mat4 depthUV;
      varying vec2 sampleUV;
      varying vec2 viewportUV;
      void main() {
        gl_Position = vec4(position.xy, 0., 1.);
        viewportUV = uv;
        vec2 screen = vec2(uv.x, 1. - uv.y);
        sampleUV = (depthUV * vec4(screen, 0., 1.)).xy;
      }`,
    fragmentShader: `
      uniform sampler2D image;
      uniform sampler2D handRegion;
      uniform bool hasHand;
      uniform mat4 projection;
      varying vec2 sampleUV;
      varying vec2 viewportUV;
      void main() {
        if (any(lessThan(sampleUV, vec2(0.))) || any(greaterThan(sampleUV, vec2(1.)))) discard;
        // Interpolate depth and coverage separately. Missing samples have
        // zero weight, so they cannot pull the edge towards the camera.
        vec2 stepUV = 0.45 / vec2(textureSize(image, 0));
        vec2 sum = texture2D(image, sampleUV + stepUV).rg
                 + texture2D(image, sampleUV - stepUV).rg
                 + texture2D(image, sampleUV + vec2(stepUV.x, -stepUV.y)).rg
                 + texture2D(image, sampleUV + vec2(-stepUV.x, stepUV.y)).rg;
        float coverage = smoothstep(0.20, 0.80, 0.25 * sum.y);
        // Near a hand the finer camera mask owns the silhouette. Otherwise
        // the depth pass would already have erased grass outside the fingers.
        if (hasHand) coverage *= 1. - texture2D(handRegion, viewportUV).a;
        if (coverage <= 0.) discard;
        float d = sum.x / sum.y;
        vec4 clip = projection * vec4(0., 0., -d, 1.);
        gl_FragDepth = 0.5 * (clip.z / clip.w + 1.);
        gl_FragColor = vec4(0., 0., 0., coverage);
      }`,
  })
  const mesh = new Mesh(new PlaneGeometry(2, 2), material)
  // Three assigns layer 1 to the first XR view and 2 to the second.
  mesh.layers.set(eye + 1)
  mesh.frustumCulled = false
  mesh.renderOrder = 100
  mesh.visible = false
  park.add(mesh)
  let filter, lastTime
  const uv = new Vector3()
  function getDepthInMeters(u, v) {
    uv.set(u, v, 0).applyMatrix4(uniforms.depthUV.value)
    const { width, height } = uniforms.image.value.image
    const x = Math.floor(uv.x * width),
      y = Math.floor(uv.y * height)
    return x >= 0 && x < width && y >= 0 && y < height ? filter.result[y * width + x] : 0
  }
  function update(view, depth, format, time, handRegion = null) {
    uniforms.handRegion.value = handRegion
    uniforms.hasHand.value = !!handRegion
    const matrix = uniforms.depthUV.value
    if (!depth || depth.isValid === false) {
      mesh.visible = time - lastTime < 65
      if (!mesh.visible) lastTime = undefined
      return
    }
    const { width, height, data } = depth
    let texture = uniforms.image.value
    if (!filter || texture.image.width !== width || texture.image.height !== height) {
      texture?.dispose()
      filter = depthFilter(width, height)
      // RG16F supports linear filtering in WebGL2 without float-linear extensions.
      texture = new DataTexture(new Uint16Array(width * height * 2), width, height, RGFormat, HalfFloatType)
      texture.minFilter = texture.magFilter = LinearFilter
      uniforms.image.value = texture
    } else if (lastTime === undefined || time - lastTime > 200) filter.reset()
    lastTime = time
    matrix.fromArray(depth.normDepthBufferFromNormView.matrix)
    const samples = format === 'float32' ? new Float32Array(data) : new Uint16Array(data)
    filter.update(view, matrix, samples, depth.rawValueToMeters, park.position.y)
    const packed = texture.image.data
    for (let i = 0; i < filter.result.length; i++) {
      const d = filter.result[i]
      packed[2 * i] = DataUtils.toHalfFloat(d)
      packed[2 * i + 1] = d ? DataUtils.toHalfFloat(1) : 0
    }
    texture.needsUpdate = true
    uniforms.projection.value.fromArray(view.projectionMatrix)
    mesh.visible = true
  }
  function dispose() {
    mesh.removeFromParent()
    uniforms.image.value?.dispose()
    mesh.geometry.dispose()
    material.dispose()
  }
  return { mesh, update, getDepthInMeters, dispose }
}
