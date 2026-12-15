import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Camera, Hand, LocateFixed, ScanLine, Trees, X } from 'lucide-react'
import Art from './icons'
import { createPark } from './park'
import './park.css'

const notices = {
  scan: 'Медленно проведи камерой над столом',
  denied: 'Для AR нужен доступ к камере и движению устройства',
  unsupported: 'AR недоступна. Попробуй Chrome на телефоне с поддержкой AR.',
  failed: 'Не удалось открыть парк. Вернись во двор и попробуй ещё раз.',
}

export default function Park({ pets, ball, close, openBrowser }) {
  const canvas = useRef(),
    overlay = useRef(),
    park = useRef()
  const [mode, setMode] = useState('preview')
  const [tool, setTool] = useState('ball')
  const scanning = mode === 'scan' || mode === 'ready'
  const active = scanning || mode === 'placed'
  const [supported, setSupported] = useState(false)
  useEffect(() => {
    let live = true
    try {
      park.current = createPark(canvas.current, overlay.current, pets, ball, setMode)
      navigator.xr
        ?.isSessionSupported('immersive-ar')
        .then((ok) => {
          if (live) setSupported(ok)
        })
        .catch(() => {})
    } catch (error) {
      console.error(error)
      queueMicrotask(() => {
        if (live) setMode('failed')
      })
    }
    return () => {
      live = false
      park.current?.destroy()
    }
  }, [pets, ball])

  const external = !supported && openBrowser
  const notice =
    notices[mode] ||
    (!active &&
      !external &&
      !supported &&
      (window.isSecureContext ? 'Браузер без поддержки AR' : 'Для камеры нужен HTTPS'))
  return (
    <section className="paw-park" aria-label="Парк на столе">
      <canvas ref={canvas} aria-label="Питомцы на лужайке" />
      <div className="park-overlay" ref={overlay}>
        <div className="park-top">
          {active ? (
            <button className="paw-round" aria-label="Закрыть AR" onClick={() => park.current.ar.stop()}>
              <X />
            </button>
          ) : (
            close && (
              <button className="paw-round" aria-label="Во двор" onClick={close}>
                <ArrowLeft />
              </button>
            )
          )}
          {!active && (
            <div className="park-title">
              <Trees size={24} />
              Парк на столе
            </div>
          )}
          {mode === 'placed' && (
            <button
              className="paw-round"
              aria-label="Переставить парк"
              onClick={() => park.current.ar.scan()}
            >
              <LocateFixed />
            </button>
          )}
        </div>
        <div className="park-bottom">
          {notice && (
            <span className="park-note park-notice" role="status">
              {notice}
            </span>
          )}
          {!active && mode !== 'failed' && (external || supported) && (
            <button
              className="paw-cta"
              disabled={mode === 'starting'}
              onClick={external || (() => park.current.ar.start())}
            >
              <Camera size={22} />
              {external ? 'Открыть AR в браузере' : mode === 'starting' ? 'Запуск AR…' : 'Включить AR'}
            </button>
          )}
          {mode === 'ready' && (
            <button className="paw-cta" onClick={() => park.current.ar.place()}>
              <ScanLine />
              Поставить здесь
            </button>
          )}
          {!scanning && mode !== 'failed' && (
            <>
              <div className="park-tools" role="group" aria-label="Игры в парке">
                {[
                  ['ball', 'Мяч', <Art name={ball} size={29} />],
                  ['call', 'Позвать', <Hand size={26} />],
                  ['mushroom', 'Грибок', <Art name="mushroom" size={29} />],
                ].map(([id, label, icon]) => (
                  <button
                    key={id}
                    aria-pressed={tool === id}
                    onClick={() => {
                      park.current.choose(id)
                      setTool(id)
                    }}
                  >
                    {icon}
                    {label}
                  </button>
                ))}
              </div>
              <span className="park-note">
                {tool === 'mushroom'
                  ? 'Питомцы обходят грибок. Повторное касание убирает его.'
                  : navigator.maxTouchPoints
                    ? 'Переноси питомца двумя пальцами'
                    : 'Питомцев можно переносить мышью'}
              </span>
            </>
          )}
        </div>
      </div>
    </section>
  )
}
