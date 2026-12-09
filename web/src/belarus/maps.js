import { api } from '../api/client'

const scripts = new Map()
const cooldowns = new Map()
let sequence = 0

function loadSdk(key) {
  if (scripts.has(key)) return scripts.get(key)
  const namespace = 'belarusMaps' + ++sequence
  const promise = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    const timer = setTimeout(fail, 8000)
    function fail() {
      clearTimeout(timer)
      script.remove()
      reject(new Error('Яндекс Карты не загрузились'))
    }
    script.async = true
    script.src = 'https://api-maps.yandex.ru/2.1/?' + new URLSearchParams({
      apikey: key, ns: namespace, lang: 'ru_RU', coordorder: 'latlong',
    })
    script.onerror = fail
    script.onload = () => {
      const maps = window[namespace]
      if (!maps) return fail()
      maps.ready(() => { clearTimeout(timer); resolve(maps) }, fail)
    }
    document.head.appendChild(script)
  }).catch(error => { scripts.delete(key); throw error })
  scripts.set(key, promise)
  return promise
}

// The SDK can load normally and report quota errors only on panorama.locate.
// Try both initialization and the actual operation with each key, once per attempt.
export async function withYandex(firstKey, count = 1, operation, cancelled) {
  for (let slot = 0; slot < count; slot++) {
    if (cancelled()) return
    const id = firstKey + '/' + slot
    if (Date.now() < (cooldowns.get(id) || 0)) continue
    try {
      const key = slot === 0 ? firstKey : (await api.get('/api/belarus/maps-key/' + slot)).key
      const maps = await loadSdk(key)
      if (cancelled()) return
      return await operation(maps, () => cooldowns.set(id, Date.now() + 10 * 60 * 1000))
    } catch {
      if (cancelled()) return
      cooldowns.set(id, Date.now() + 10 * 60 * 1000)
    }
  }
  throw new Error('Яндекс Карты временно недоступны')
}

const preparedScenes = new WeakSet()

function hideAddressLabels(scene) {
  if (preparedScenes.has(scene)) return scene
  preparedScenes.add(scene)

  // House numbers and street names are text markers drawn into the panorama canvas.
  const icons = scene.getMarkers().filter(marker => {
    const style = marker.properties.get('style')
    return style && style !== 'markerStyle'
  })
  scene.getMarkers = () => icons

  const arrows = scene.getConnectionArrows()
  const markers = scene.getConnectionMarkers()
  for (const link of [...arrows, ...markers]) {
    link.properties.set({ name: '', description: '' })
  }

  // The player loads adjacent scenes itself, including desktop click-to-jump targets.
  const nodes = scene.getGraph()?.getNodes() ?? []
  for (const link of [...arrows, ...markers, ...nodes]) {
    const loadScene = link.getConnectedPanorama.bind(link)
    link.getConnectedPanorama = () => loadScene().then(hideAddressLabels)
  }
  return scene
}

export async function locatePanorama(maps, point) {
  if (!maps.panorama.isSupported()) return null
  let timer
  try {
    const [scene] = await Promise.race([
      maps.panorama.locate(point),
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Таймаут панорамы')), 8000) }),
    ])
    if (!scene || maps.coordSystem.geo.getDistance(point, scene.getPosition().slice(0, 2)) > 100) return null
    return hideAddressLabels(scene)
  } finally { clearTimeout(timer) }
}

export const countryBounds = [[51.2, 23.1], [56.2, 32.9]]
