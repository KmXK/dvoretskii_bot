import { DataTexture, FloatType, Matrix4, Mesh, PlaneGeometry, RedFormat, ShaderMaterial } from 'three'
import { unit } from './parkModel.js'

// Write the real scene into the depth buffer before drawing the lawn. A nearer
// virtual object still wins the depth test, and covered pixels retain camera alpha.
export function depthMask(park, eye) {
  const uniforms = {
    image: { value: null },
    meters: { value: 1 },
    depthUV: { value: new Matrix4() },
    projection: { value: new Matrix4() },
    groundTolerance: { value: 0.01 / unit },
  }
  const material = new ShaderMaterial({
    uniforms,
    colorWrite: false,
    vertexShader: `
      uniform mat4 depthUV;
      varying vec2 sampleUV;
      varying vec3 ray;
      varying vec2 elevation;
      void main() {
        gl_Position = vec4(position.xy, 0., 1.);
        vec2 screen = vec2(uv.x, 1. - uv.y);
        sampleUV = (depthUV * vec4(screen, 0., 1.)).xy;
        vec4 p = inverse(projectionMatrix) * gl_Position;
        ray = p.xyz / -p.z;
        mat4 toPark = inverse(modelViewMatrix);
        elevation = vec2(toPark[3].y, (toPark * vec4(ray, 0.)).y);
      }`,
    fragmentShader: `
      uniform sampler2D image;
      uniform float meters;
      uniform float groundTolerance;
      uniform mat4 projection;
      varying vec2 sampleUV;
      varying vec3 ray;
      varying vec2 elevation;
      void main() {
        if (any(lessThan(sampleUV, vec2(0.))) || any(greaterThan(sampleUV, vec2(1.)))) discard;
        float d = texture2D(image, sampleUV).r * meters;
        // Reject unknown distances and noisy returns from the tabletop.
        if (!(d > 0.) || elevation.x + d * elevation.y < groundTolerance) discard;
        vec4 clip = projection * vec4(ray * d, 1.);
        gl_FragDepth = 0.5 * (clip.z / clip.w + 1.);
        gl_FragColor = vec4(0.);
      }`,
  })
  const mesh = new Mesh(new PlaneGeometry(2, 2), material)
  // Three assigns layer 1 to the first XR view and 2 to the second.
  mesh.layers.set(eye + 1)
  mesh.frustumCulled = false
  mesh.renderOrder = -1
  mesh.visible = false
  park.add(mesh)
  function update(view, depth, format) {
    const { width, height, data } = depth
    let texture = uniforms.image.value
    if (!texture || texture.image.width !== width || texture.image.height !== height) {
      texture?.dispose()
      texture = new DataTexture(new Float32Array(width * height), width, height, RedFormat, FloatType)
      uniforms.image.value = texture
    }
    // Copy while the XRFrame is active. Luminance-alpha packs a native 16-bit value.
    texture.image.data.set(format === 'float32' ? new Float32Array(data) : new Uint16Array(data))
    texture.needsUpdate = true
    uniforms.meters.value = depth.rawValueToMeters
    uniforms.depthUV.value.fromArray(depth.normDepthBufferFromNormView.matrix)
    uniforms.projection.value.fromArray(view.projectionMatrix)
    mesh.visible = true
  }
  function dispose() {
    mesh.removeFromParent()
    uniforms.image.value?.dispose()
    mesh.geometry.dispose()
    material.dispose()
  }
  return { mesh, update, dispose }
}
