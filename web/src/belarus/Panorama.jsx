import { useEffect, useRef, useState } from 'react'
import { Maximize, Minimize } from 'lucide-react'
import { useAuth } from '../context/useAuth'
import { locatePanorama, withYandex } from './maps'

export default function Panorama({ round, mapsKey, keyCount, onGuess, countdown }) {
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
    withYandex(mapsKey, keyCount, async (maps, markUnavailable) => {
      const scene = await locatePanorama(maps, round.point ?? round.target)
      if (disposed) return
      if (!scene) { setWidget(true); return }
      player = new maps.panorama.Player(box.current, scene, {
        controls: ['zoomControl'], suppressMapOpenBlock: true,
      })
      player.events.add('error', () => {
        if (!disposed) { markUnavailable(); setRetry(value => value + 1) }
      })
    }, () => disposed).catch(() => { if (!disposed) setWidget(true) })
    return () => { disposed = true; player?.destroy() }
  }, [round, mapsKey, keyCount, widget, retry])

  useEffect(() => {
    if (!widget) return
    const node = viewport.current
    // Keep the widget in its wide layout so the address and map link stay in its header.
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
      <div ref={viewport} className="relative min-h-0 flex-1 overflow-clip">
        {/* Clip the cross-origin widget’s 64px header above the viewport. Anchor its credits at the bottom. */}
        {widget
          ? <iframe key={retry} src={round.panorama} title="Уличная панорама раунда"
              allow="fullscreen 'none'" className="absolute bottom-0 left-0 block origin-bottom-left border-0"
              style={{ width: 'calc(100% / var(--widget-scale, 1))', height: 'calc((100% + 64px) / var(--widget-scale, 1))',
                transform: 'scale(var(--widget-scale, 1))' }} />
          : <div ref={box} className="belarus-panorama-player absolute inset-0" />}
        <div className="absolute right-3 top-3">
          <button ref={toggleButton} type="button" aria-pressed={expanded} onClick={toggle}
            className="flex min-h-11 items-center gap-2 rounded-xl bg-spotify-dark px-3 font-semibold text-white">
            {expanded ? <Minimize size={18} /> : <Maximize size={18} />}
            {expanded ? 'Свернуть' : 'На весь экран'}
          </button>
        </div>
      </div>
      {expanded && onGuess && <div className="flex items-center justify-center gap-4 bg-spotify-dark p-2">
        {countdown != null && <span role="timer" className="tabular-nums">{countdown} с</span>}
        <button type="button" onClick={onGuess} className="rounded-xl bg-gold px-5 py-3 font-bold text-black">Указать на карте</button>
      </div>}
    </div>
    <div className="flex items-center justify-between gap-3 text-xs text-spotify-text">
      {onGuess && <span>Угадай, откуда начался обзор.</span>}
      <button className="underline" onClick={() => { setWidget(!mapsKey); setRetry(v => v + 1) }}>Перезагрузить вид</button>
    </div>
  </>
}
