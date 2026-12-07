import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { countryBounds, withYandex } from './maps'

const markers = { guess: '#5948b8', target: '#197642', friend: '#b04e17' }

function resultPoints(answer, friend) {
  if (!answer) return []
  const points = [
    { position: answer.target, role: 'target', name: 'Место съёмки' },
  ]
  if (answer.lat != null) points.unshift({ position: [answer.lat, answer.lon], role: 'guess', name: 'Твоя метка' })
  if (friend) points.push({ position: [friend.lat, friend.lon], role: 'friend', name: 'Вторая метка' })
  return points
}

function leafletMap(box, answer, friend, onSelect, initialPin) {
  const map = L.map(box, { minZoom: 4, maxZoom: 19, worldCopyJump: true })
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
  }).addTo(map)
  const points = resultPoints(answer, friend)
  map.fitBounds(points.length ? points.map(p => p.position) : countryBounds,
    { padding: [24, 24], maxZoom: 16 })
  function mark(position, role, name) {
    return L.circleMarker(position, {
      radius: 8, color: 'white', weight: 3, fillColor: markers[role], fillOpacity: 1,
    }).addTo(map).bindTooltip(name)
  }
  for (const p of points) {
    if (p.role !== 'target') L.polyline([p.position, answer.target], { color: markers[p.role], dashArray: '5 5' }).addTo(map)
  }
  for (const p of points) mark(p.position, p.role, p.name)
  let pin = initialPin && mark(initialPin, 'guess', 'Твоя метка')
  function select(latlng) {
    const { lat, lng } = latlng.wrap()
    if (pin) pin.setLatLng([lat, lng])
    else pin = mark([lat, lng], 'guess', 'Твоя метка')
    onSelect([lat, lng])
  }
  if (!answer) {
    map.on('click', event => select(event.latlng))
    map.on('keypress', event => { if (event.originalEvent.key === 'Enter') select(map.getCenter()) })
  }
  const observer = new ResizeObserver(() => map.invalidateSize())
  observer.observe(box)
  return () => { observer.disconnect(); map.remove() }
}

function yandexMap(maps, box, answer, friend, onSelect, initialPin) {
  const map = new maps.Map(box, { center: [53.7, 28], zoom: 6, controls: ['zoomControl'] },
    { maxZoom: answer ? 16 : 19 })
  const points = resultPoints(answer, friend)
  const bounds = points.length ? maps.util.bounds.fromPoints(points.map(p => p.position)) : countryBounds
  map.setBounds(bounds, { zoomMargin: 30 })
  function mark(position, role, name) {
    const pin = new maps.Placemark(position, { hintContent: name }, { preset: 'islands#circleDotIcon', iconColor: markers[role] })
    map.geoObjects.add(pin)
    return pin
  }
  for (const p of points) {
    if (p.role !== 'target') map.geoObjects.add(new maps.Polyline([p.position, answer.target], {}, { strokeColor: markers[p.role], strokeWidth: 3 }))
  }
  for (const p of points) mark(p.position, p.role, p.name)
  let pin = initialPin && mark(initialPin, 'guess', 'Твоя метка')
  const select = position => {
    if (pin) pin.geometry.setCoordinates(position)
    else pin = mark(position, 'guess', 'Твоя метка')
    onSelect(position)
  }
  const keydown = event => { if (event.key === 'Enter' && !answer && event.target === box) select(map.getCenter()) }
  if (!answer) map.events.add('click', event => select(event.get('coords')))
  box.addEventListener('keydown', keydown)
  return () => { box.removeEventListener('keydown', keydown); map.destroy() }
}

export default function GuessMap({ mapsKey, keyCount, answer, friend, onSelect, defaultPin }) {
  const box = useRef(null)
  const initialPin = useRef(defaultPin)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let dispose, cancelled = false
    const node = box.current
    async function mount() {
      if (mapsKey) {
        try {
          dispose = await withYandex(mapsKey, keyCount, maps => yandexMap(maps, node, answer, friend, onSelect, initialPin.current), () => cancelled)
          if (cancelled) dispose?.()
          return
        } catch { /* The same independently sourced game points work on the fallback map. */ }
      }
      if (!cancelled) dispose = leafletMap(node, answer, friend, onSelect, initialPin.current)
    }
    mount().catch(() => { if (!cancelled) setFailed(true) })
    return () => { cancelled = true; dispose?.() }
  }, [mapsKey, keyCount, answer, friend, onSelect])
  return <>
    <div ref={box} tabIndex={0} aria-label="Карта Беларуси"
      className="relative isolate h-[45svh] min-h-64 max-h-[32rem] w-full overflow-hidden rounded-2xl bg-spotify-gray" />
    {failed && <p role="alert">Не удалось открыть карту. Обнови страницу.</p>}
    {answer && <div className="flex flex-wrap gap-4 text-xs text-spotify-text">
      {resultPoints(answer, friend).map(p => <span className="flex items-center gap-1" key={p.role}>
        <i className="size-3 rounded-full" style={{ backgroundColor: markers[p.role] }} />{p.name}
      </span>)}
    </div>}
  </>
}
