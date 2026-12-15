import { HandLandmarker } from '@mediapipe/tasks-vision'
import '@mediapipe/tasks-vision/vision_wasm_module_internal.js'

let detector
self.onmessage = async ({ data }) => {
  try {
    if (data.model) {
      // The bundled module has already registered ModuleFactory in this worker.
      detector = await HandLandmarker.createFromOptions(
        { wasmLoaderPath: '', wasmBinaryPath: data.wasm },
        { baseOptions: { modelAssetPath: data.model }, runningMode: 'VIDEO', numHands: 1 },
      )
      self.postMessage({ ready: true })
      return
    }
    const image = new ImageData(new Uint8ClampedArray(data.buffer), data.width, data.height)
    const result = detector.detectForVideo(image, data.time)
    self.postMessage({ points: result.landmarks[0], buffer: data.buffer }, [data.buffer])
  } catch {
    self.postMessage({ failed: true })
  }
}
