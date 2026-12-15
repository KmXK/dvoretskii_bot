import { Camera, Matrix4, Mesh, PlaneGeometry, ShaderMaterial, WebGLRenderTarget } from 'three'
import HandWorker from './parkHandWorker.js?worker&inline'
// Unmodified MediaPipe Hand Landmarker v1, bundled for local inference.
// https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task
import model from './hand_landmarker.task?url'
import wasm from '@mediapipe/tasks-vision/vision_wasm_module_internal.wasm?url'
import { handMask } from './parkHandMask.js'
import { fingerRay } from './parkInput.js'

// Camera frames stay in the current origin. Only one downsampled frame may be
// in flight, with the exact camera pose that produced it.
export function parkVision(renderer, input, inversePark, report, park) {
  const worker = new HandWorker()
  const mask = handMask(park)
  const target = new WebGLRenderTarget(1, 1, { depthBuffer: false })
  const camera = new Camera()
  const quad = new Mesh(
    new PlaneGeometry(2, 2),
    new ShaderMaterial({
      uniforms: { frame: { value: null } },
      vertexShader: `
        varying vec2 sampleUV;
        void main() {
          sampleUV = vec2(uv.x, 1. - uv.y);
          gl_Position = vec4(position.xy, 0., 1.);
        }`,
      fragmentShader: `
        varying vec2 sampleUV;
        uniform sampler2D frame;
        void main() { gl_FragColor = texture2D(frame, sampleUV); }`,
    }),
  )
  quad.frustumCulled = false
  const toPark = new Matrix4(),
    unproject = new Matrix4()
  let ready = false,
    disposed = false,
    buffer,
    last = -Infinity,
    lost,
    captured
  function dispose() {
    if (disposed) return
    disposed = true
    clearTimeout(watchdog)
    clearTimeout(lost)
    worker.terminate()
    mask.dispose()
    target.dispose()
    quad.geometry.dispose()
    quad.material.dispose()
    input.hand()
  }
  function failed() {
    if (disposed) return
    dispose()
    report('failed')
  }
  let watchdog = setTimeout(failed, 25000)
  worker.onerror = failed
  worker.onmessage = ({ data }) => {
    if (disposed) return
    clearTimeout(watchdog)
    if (data.failed) return failed()
    ready = true
    if (data.ready) return report('looking')
    buffer = new Uint8Array(data.buffer)
    if (!data.points || performance.now() - captured > 350) return
    mask.capture(data.points, target.width, target.height, captured, buffer)
    const finger = fingerRay(data.points, target.width / target.height, unproject, toPark)
    if (!finger) return
    report(input.fingers(finger))
    clearTimeout(lost)
    lost = setTimeout(() => {
      input.hand()
      report('looking')
    }, 250)
  }
  worker.postMessage({
    model: new URL(model, document.baseURI).href,
    wasm: new URL(wasm, document.baseURI).href,
  })
  function update(view, time, occlude) {
    if (disposed) return
    const now = performance.now()

    const previous = renderer.getRenderTarget()
    const xr = renderer.xr
    const enabled = xr.enabled
    try {
      const cam = view?.camera
      const texture = cam && xr.getCameraTexture(cam)
      const region = mask.show(occlude, now, texture)
      if (!view || !ready || time - last < 27) return region
      if (!texture) return failed()
      const ratio = 384 / Math.max(cam.width, cam.height)
      const width = Math.round(cam.width * ratio),
        height = Math.round(cam.height * ratio)
      target.setSize(width, height)
      if (buffer?.length !== width * height * 4) buffer = new Uint8Array(width * height * 4)
      unproject.fromArray(view.projectionMatrix).invert()
      toPark.fromArray(view.transform.matrix).premultiply(inversePark)
      quad.material.uniforms.frame.value = texture
      xr.enabled = false
      renderer.setRenderTarget(target)
      renderer.render(quad, camera)
      renderer.readRenderTargetPixels(target, 0, 0, width, height, buffer)
      ready = false
      last = time
      captured = now
      watchdog = setTimeout(failed, 4000)
      worker.postMessage({ buffer: buffer.buffer, width, height, time }, [buffer.buffer])
      return region
    } catch {
      failed()
    } finally {
      quad.material.uniforms.frame.value = null
      xr.enabled = enabled
      renderer.setRenderTarget(previous)
    }
  }
  return { update, dispose }
}
