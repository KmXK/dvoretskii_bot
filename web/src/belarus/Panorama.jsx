import { useEffect, useRef, useState } from 'react'
import { loadYandex } from './maps'

export default function Panorama({ round, mapsKey }) {
  const box = useRef(null)
  const [widget, setWidget] = useState(!mapsKey)
  const [retry, setRetry] = useState(0)

  useEffect(() => {
    if (widget) return
    let disposed = false
    let player
    const timer = setTimeout(() => setWidget(true), 17000)
    async function open() {
      const maps = await loadYandex(mapsKey)
      if (disposed) return
      if (!maps.panorama.isSupported()) throw new Error()
      const [scene] = await maps.panorama.locate(round.point)
      if (disposed) return
      if (!scene || maps.coordSystem.geo.getDistance(round.point, scene.getPosition().slice(0, 2)) > 100) {
        throw new Error()
      }
      player = new maps.panorama.Player(box.current, scene, {
        controls: ['zoomControl', 'fullscreenControl'], suppressMapOpenBlock: true,
      })
      clearTimeout(timer)
      player.events.add('error', () => { if (!disposed) setWidget(true) })
    }
    open().catch(() => { if (!disposed) setWidget(true) })
    return () => { disposed = true; clearTimeout(timer); player?.destroy() }
  }, [round, mapsKey, widget, retry])

  return <>
    {widget
      ? <iframe key={retry} src={round.panorama} title="Уличная панорама раунда"
          className="block h-[48svh] min-h-64 max-h-[34rem] w-full rounded-2xl border-0" allowFullScreen />
      : <div ref={box} className="h-[48svh] min-h-64 max-h-[34rem] w-full overflow-hidden rounded-2xl" />}
    <div className="flex items-center justify-between gap-3 text-xs text-spotify-text">
      <span>Угадай, откуда начался обзор.</span>
      <button className="underline" onClick={() => setRetry(v => v + 1)}>Перезагрузить вид</button>
    </div>
  </>
}
