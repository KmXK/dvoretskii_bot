import { useEffect, useRef, useState } from 'react'
import { Maximize, Minimize } from 'lucide-react'
import { useAuth } from '../context/useAuth'
import { loadYandex } from './maps'

export default function Panorama({ round, mapsKey, onGuess }) {
  const box = useRef(null)
  const frame = useRef(null)
  const viewport = useRef(null)
  const toggleButton = useRef(null)
  const ownsTelegramFullscreen = useRef(false)
  const { mode, webApp } = useAuth()
  const [expanded, setExpanded] = useState(false)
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
        controls: ['zoomControl'], suppressMapOpenBlock: true,
      })
      clearTimeout(timer)
      player.events.add('error', () => { if (!disposed) setWidget(true) })
    }
    open().catch(() => { if (!disposed) setWidget(true) })
    return () => { disposed = true; clearTimeout(timer); player?.destroy() }
  }, [round, mapsKey, widget, retry])

  useEffect(() => {
    if (!widget) return
    const node = viewport.current
    // At narrow widths the widget can put its street title and provider link in the
    // same part of the header. Give them separate space, then fit the whole view.
    const fit = () => node.style.setProperty('--widget-scale', String(Math.min(1, node.clientWidth / 560) || 1))
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(node)
    return () => observer.disconnect()
  }, [widget])

  useEffect(() => {
    if (!expanded) return
    const container = frame.current
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    function close() { setExpanded(false); toggleButton.current?.focus() }
    function onKey(event) { if (event.key === 'Escape') close() }
    function onBrowserChange() { if (document.fullscreenElement !== container) close() }
    function onTelegramChange() { if (!webApp.isFullscreen) close() }
    window.addEventListener('keydown', onKey)
    document.addEventListener('fullscreenchange', onBrowserChange)
    if (mode === 'miniapp') webApp.onEvent('fullscreenChanged', onTelegramChange)
    return () => {
      window.removeEventListener('keydown', onKey)
      document.removeEventListener('fullscreenchange', onBrowserChange)
      if (mode === 'miniapp') webApp.offEvent('fullscreenChanged', onTelegramChange)
      document.body.style.overflow = previousOverflow
      if (document.fullscreenElement === container) document.exitFullscreen().catch(() => {})
      if (ownsTelegramFullscreen.current) {
        ownsTelegramFullscreen.current = false
        webApp.exitFullscreen()
      }
    }
  }, [expanded, mode, webApp])

  function toggle() {
    setExpanded(!expanded)
    if (expanded) return
    if (mode === 'miniapp' && webApp.isVersionAtLeast('8.0') && webApp.requestFullscreen) {
      if (!webApp.isFullscreen) {
        ownsTelegramFullscreen.current = true
        webApp.requestFullscreen()
      }
    } else if (document.fullscreenEnabled) {
      // Some mobile WebViews reject native fullscreen. The expanded layout also works on its own.
      frame.current.requestFullscreen().catch(() => {})
    } else if (mode === 'miniapp') {
      webApp.expand()
    }
  }

  return <>
    <div ref={frame} className={expanded
      ? 'fixed inset-0 z-[100] flex flex-col bg-black pt-[max(env(safe-area-inset-top),var(--tg-content-safe-area-inset-top,0px))] pb-[max(env(safe-area-inset-bottom),var(--tg-content-safe-area-inset-bottom,0px))]'
      : 'relative flex h-[48svh] min-h-64 max-h-[34rem] flex-col overflow-hidden rounded-2xl bg-black'}>
      <div ref={viewport} className="relative min-h-0 flex-1 overflow-hidden">
        {widget
          ? <iframe key={retry} src={round.panorama} title="Уличная панорама раунда"
              allow="fullscreen 'none'" className="absolute left-0 top-0 block origin-top-left border-0"
              style={{ width: 'calc(100% / var(--widget-scale, 1))', height: 'calc(100% / var(--widget-scale, 1))',
                transform: 'scale(var(--widget-scale, 1))' }} />
          : <div ref={box} className="absolute inset-0" />}
        {/* The cross-origin widget puts its address at top right (up to half the width),
            beside its controls. Keep the provider link at top left and the credits below visible. */}
        <div className={widget
          ? 'absolute right-0 top-0 flex h-16 w-[calc(50%+76px*var(--widget-scale,1))] items-center justify-end rounded-bl-xl bg-spotify-dark px-3'
          : 'absolute right-3 top-3'}>
          <button ref={toggleButton} type="button" aria-pressed={expanded} onClick={toggle}
            className="flex min-h-11 items-center gap-2 rounded-xl bg-spotify-dark px-3 font-semibold text-white">
            {expanded ? <Minimize size={18} /> : <Maximize size={18} />}
            {expanded ? 'Свернуть' : 'На весь экран'}
          </button>
        </div>
      </div>
      {expanded && <div className="flex justify-center bg-spotify-dark p-2">
        <button type="button" onClick={onGuess} className="rounded-xl bg-gold px-5 py-3 font-bold text-black">Указать на карте</button>
      </div>}
    </div>
    <div className="flex items-center justify-between gap-3 text-xs text-spotify-text">
      <span>Угадай, откуда начался обзор.</span>
      <button className="underline" onClick={() => { setWidget(!mapsKey); setRetry(v => v + 1) }}>Перезагрузить вид</button>
    </div>
  </>
}
