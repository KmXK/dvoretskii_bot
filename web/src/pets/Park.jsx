import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Camera, Hand, Heart, Layers, LocateFixed, ScanLine, Trees, X } from 'lucide-react'
import Art from './icons'
import { createPark } from './park'
import { parkCamera } from './parkCamera'
import './park.css'

const gestures = {
  loading: 'Загружаем распознавание рук…',
  failed: 'Распознавание рук недоступно. Переноси питомца двумя пальцами по экрану.',
  looking: 'Покажи руку целиком над парком',
  following: 'Проведи пальцем над питомцем или возьми его щипком',
  stroke: '',
  held: 'Разожми пальцы, чтобы отпустить',
  miss: 'Разожми пальцы и повтори над питомцем',
  native: 'Возьми питомца большим и указательным пальцами',
}

const notices = {
  timeout: 'AR не ответил за 12 секунд. Попробуй камеру без AR.',
  busy: 'Браузер занят другим сеансом AR. Закрой предыдущую вкладку с парком.',
  cameraTimeout: 'Камера не ответила за 12 секунд. Проверь разрешение в браузере.',
  cameraError: 'Не удалось включить камеру. Проверь, свободна ли она.',
  camera: 'Без привязки к столу и распознавания предметов',
  openingCamera: 'Ждём доступа к камере…',
  starting: 'Браузер открывает AR…',
  scan: 'Медленно проведи камерой над столом',
  denied: 'Проверь разрешения камеры и AR для этого сайта',
  unsupported: 'AR недоступна. Попробуй Chrome на телефоне с поддержкой AR.',
  failed: 'Не удалось открыть парк. Вернись во двор и попробуй ещё раз.',
}

export default function Park({ pets, ball, close, openBrowser }) {
  const video = useRef(),
    camera = useRef(),
    canvas = useRef(),
    overlay = useRef(),
    hearts = useRef(),
    park = useRef()
  const [mode, setMode] = useState('preview')
  const [gesture, setGesture] = useState(null)
  const [tool, setTool] = useState('ball')
  const [occlude, setOcclude] = useState(true)
  const scanning = mode === 'scan' || mode === 'ready'
  const placed = mode === 'placed' || mode === 'placedDepth'
  const active = scanning || placed
  const waiting = mode === 'starting' || mode === 'openingCamera'
  const usingCamera = mode === 'camera' || mode === 'openingCamera'
  const canStart = !active && !waiting && !usingCamera && mode !== 'failed'
  const [supported, setSupported] = useState(false)
  useEffect(() => {
    let live = true
    try {
      camera.current = parkCamera(video.current, (next) => {
        if (live) setMode(next)
      })
      park.current = createPark(canvas.current, overlay.current, pets, ball, setMode, setGesture, hearts.current)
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
    const stopCamera = () => {
      if (document.hidden) camera.current?.stop()
    }
    document.addEventListener('visibilitychange', stopCamera)
    return () => {
      live = false
      document.removeEventListener('visibilitychange', stopCamera)
      camera.current?.stop()
      park.current?.destroy()
    }
  }, [pets, ball])

  useEffect(() => {
    park.current?.ar.setOcclusion(occlude)
  }, [occlude, pets, ball])

  const external = !supported && openBrowser
  const notice =
    notices[mode] ||
    (placed && gestures[gesture]) ||
    (!active &&
      !external &&
      !supported &&
      (window.isSecureContext ? 'Браузер без поддержки AR' : 'Для камеры нужен HTTPS'))
  return (
    <section className="paw-park" aria-label="Парк на столе">
      <video className="park-video" ref={video} muted playsInline hidden={mode !== 'camera'} />
      <canvas ref={canvas} aria-label="Питомцы на лужайке" />
      <div className="park-overlay" ref={overlay}>
        <div className="park-hearts" ref={hearts} aria-hidden="true" hidden>
          <Heart />
          <Heart />
          <Heart />
        </div>
        <div className="park-top">
          {active || usingCamera || waiting ? (
            <button
              className="paw-round"
              aria-label={waiting ? 'Отменить запуск' : usingCamera ? 'Выключить камеру' : 'Закрыть AR'}
              onClick={() => (usingCamera ? camera.current.stop() : park.current.ar.stop())}
            >
              <X />
            </button>
          ) : (
            close && (
              <button className="paw-round" aria-label="Во двор" onClick={close}>
                <ArrowLeft />
              </button>
            )
          )}
          {!active && !usingCamera && (
            <div className="park-title">
              <Trees size={24} />
              Парк на столе
            </div>
          )}
          {mode === 'placedDepth' && (
            <button
              className="park-occlusion"
              aria-label="Перекрытие предметами"
              aria-pressed={occlude}
              onClick={() => setOcclude(!occlude)}
            >
              <Layers size={18} />
              {occlude ? 'Предметы сверху' : 'Парк сверху'}
            </button>
          )}
          {placed && (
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
          {canStart && external && (
            <button className="paw-cta" onClick={external}>
              <ScanLine size={21} /> Открыть AR в браузере
            </button>
          )}
          {canStart && supported && (
            <div className="park-launchers">
              <button className="paw-cta" onClick={() => park.current.ar.start(true)}>
                <ScanLine size={21} /> Простой AR
              </button>
              <button className="park-video-button" onClick={() => park.current.ar.start()}>
                AR с глубиной
              </button>
            </div>
          )}
          {canStart && supported && (
            <button className="park-video-button" onClick={() => park.current.ar.start(false, true)}>
              <Hand size={19} /> AR с руками
            </button>
          )}
          {canStart && navigator.mediaDevices?.getUserMedia && (
            <button className="park-video-button" onClick={() => camera.current.start()}>
              <Camera size={19} /> Камера без AR
            </button>
          )}
          {mode === 'ready' && (
            <button className="paw-cta" onClick={() => park.current.ar.place()}>
              <ScanLine />
              Поставить здесь
            </button>
          )}
          {!waiting && !scanning && mode !== 'failed' && (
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
              {!gesture && (!notice || tool === 'mushroom') && (!canStart || !supported) && (
                <span className="park-note">
                  {tool === 'mushroom'
                    ? 'Питомцы обходят грибок. Повторное касание убирает его.'
                    : navigator.maxTouchPoints
                      ? 'Переноси питомца двумя пальцами'
                      : 'Питомцев можно переносить мышью'}
                </span>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  )
}
