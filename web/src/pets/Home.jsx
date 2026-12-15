import { useEffect, useRef, useState } from 'react'
import { ChevronLeft, ChevronRight, History, X } from 'lucide-react'
import { book } from './book'
import { coats, grades } from './fur'

export function Album({ home, stage, close, history }) {
  const focus = home.clean ? home.delivery[0] : home.seen.at(-1)
  const first = focus ? focus.kind * 3 + Math.floor(focus.coat / 6) : 0
  const [page, setPage] = useState(first)
  const modal = useRef(),
    paper = useRef(),
    handle = useRef()
  useEffect(() => {
    const volume = book(paper.current, home, stage.current, first, setPage, (fade) => {
      if (modal.current) modal.current.style.opacity = 1 - fade
    })
    handle.current = volume
    return () => volume.destroy()
  }, [home, stage, first])
  const go = (page) => handle.current.go(page)
  const kind = Math.floor(page / 3)
  const shut = () => handle.current.close(close)
  const showHistory = () => handle.current.close(history)
  return (
    <div ref={modal} className="paw-modal scrapbook" onClick={shut}>
      <section role="dialog" aria-modal="true" aria-label="Альбом" onClick={(e) => e.stopPropagation()}>
        <div className="paw-row">
          <button onClick={showHistory}>
            <History size={17} />
            История ухода
          </button>
          <b>
            {home.completed ? '🏅 ' : null}
            {home.seen.length} / 54
          </b>
          <button aria-label="Закрыть" onClick={shut}>
            <X />
          </button>
        </div>
        <div className="tabs">
          {['Кролики', 'Щенки', 'Котята'].map((name, i) => (
            <button key={i} aria-pressed={kind === i} onClick={() => go(i * 3)}>
              {name}
            </button>
          ))}
        </div>
        <article>
          <canvas ref={paper} aria-label="Разворот альбома" />
          <span className="sr-only" aria-live="polite">
            {coats
              .slice((page % 3) * 6, (page % 3) * 6 + 6)
              .map(
                ([name], i) =>
                  name +
                  (home.seen.some((p) => p.kind === kind && p.coat === (page % 3) * 6 + i)
                    ? ' открыт'
                    : ' неизвестен'),
              )
              .join(', ')}
          </span>
          <div className="paw-row">
            <button aria-label="Назад по альбому" disabled={!page} onClick={() => handle.current.step(-1)}>
              <ChevronLeft />
            </button>
            {page + 1} / 9
            <button
              aria-label="Дальше по альбому"
              disabled={page === 8}
              onClick={() => handle.current.step(1)}
            >
              <ChevronRight />
            </button>
          </div>
        </article>
        {home.completed && <center>🐾 Хранитель чистых лапок</center>}
        <small>
          {home.tiers.map(([weight], i) => (
            <span key={i}>
              {grades[i]} · {weight}%
            </span>
          ))}
        </small>
      </section>
    </div>
  )
}

let last
async function forecast(signal) {
  if (last && Date.now() - last.time < 900000) return last
  const response = await fetch(
    'https://api.open-meteo.com/v1/forecast?latitude=53.9&longitude=27.56&current=temperature_2m,weather_code,is_day',
    { signal, referrerPolicy: 'no-referrer' },
  )
  const { current } = await response.json()
  const { weather_code: c, temperature_2m: t, is_day } = current
  if (!Number.isFinite(t) || !Number.isInteger(c)) throw Error()
  const type =
    c >= 95
      ? 'Гроза'
      : (c >= 71 && c <= 77) || c === 85 || c === 86
        ? 'Снег'
        : c >= 51
          ? 'Дождь'
          : c >= 45
            ? 'Туман'
            : c > 1
              ? 'Облачно'
              : 'Ясно'
  last = { time: Date.now(), temp: Math.round(t), night: !is_day, type }
  return last
}
export function Weather({ setWinter }) {
  const [sky, setSky] = useState(null)
  useEffect(() => {
    let live = true,
      controller
    async function refresh() {
      controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), 9000)
      try {
        const data = await forecast(controller.signal)
        if (live) {
          setSky(data)
          setWinter(data.type === 'Снег' || data.temp <= 0)
        }
      } catch {
        if (live) setSky(false)
      } finally {
        clearTimeout(timer)
      }
    }
    refresh()
    const id = setInterval(refresh, 900000)
    return () => {
      live = false
      controller.abort()
      clearInterval(id)
    }
  }, [setWinter])
  const snow = sky?.type === 'Снег'
  return (
    <>
      {sky && (
        <div className={'paw-sky ' + (sky.night ? 'night' : '')} data-type={sky.type}>
          {(snow || ['Гроза', 'Дождь'].includes(sky.type)) &&
            Array.from({ length: 64 }, (_, i) => (
              <i
                key={i}
                style={{
                  left: ((i * 37) % 113) + '%',
                  animationDelay: -(i % 17) * 0.37 + 's',
                  animationDuration: (snow ? 4 + (i % 5) : 0.65 + (i % 7) * 0.07) + 's',
                }}
              />
            ))}
        </div>
      )}
      <a className="paw-daily weather" href="https://open-meteo.com/" target="_blank" rel="noreferrer">
        Минск · {sky ? sky.temp + '° · ' + sky.type : sky === null ? '…' : 'нет данных'}{' '}
        <small>Open-Meteo</small>
      </a>
    </>
  )
}
