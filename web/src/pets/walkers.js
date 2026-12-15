import modelsUrl from './walkers.glb?url'

let loading
const bodies = []
export function loadWalkers() {
  loading ??= import('three/addons/loaders/GLTFLoader.js')
    .then(async ({ GLTFLoader }) => {
      const { scene } = await new GLTFLoader().loadAsync(modelsUrl)
      for (let kind = 0; kind < 3; kind++) {
        const geometry = scene.getObjectByName('Pet' + kind).geometry
        geometry.computeVertexNormals()
        bodies[kind] = geometry
      }
    })
    .catch((error) => {
      loading = null
      throw error
    })
  return loading
}
export function bodyGeometry(kind) {
  return bodies[kind]
}
