import { useEffect, useState } from 'react'
import { ChevronLeft, ChevronRight, History, PawPrint, X } from 'lucide-react'
import { coats, grades, rarity } from './fur'

export function Parcel({ open, busy, unwrap }) {
  return (
    <button
      aria-label="Посылка"
      className={'parcel ' + (open ? 'opened' : '')}
      onClick={unwrap}
      disabled={busy || open}
    >
      <i />
      <i />
      <span>
        <PawPrint fill="currentColor" size={35} />
      </span>
    </button>
  )
}
function Print({ pet, stage }) {
  const [src, setSrc] = useState('')
  useEffect(() => {
    const id = requestAnimationFrame(() => setSrc(stage.current.portrait(pet)))
    return () => cancelAnimationFrame(id)
  }, [pet, stage])
  return src && <img src={src} alt={pet.name} />
}
export function Album({ home, stage, close, history }) {
  const focus = home.delivery[0] ?? home.seen.at(-1)
  const [page, go] = useState(focus ? focus.kind * 3 + Math.floor(focus.coat / 6) : 0)
  const kind = Math.floor(page / 3)
  return (
    <div className="paw-modal scrapbook" onClick={close}>
      <section role="dialog" aria-label="Альбом" onClick={(e) => e.stopPropagation()}>
        <div className="paw-row">
          <button onClick={history}>
            <History size={17} />
            История ухода
          </button>
          <b>{home.seen.length} / 54</b>
          <button aria-label="Закрыть" onClick={close}>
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
        <article key={page}>
          <div className="prints">
            {Array.from({ length: 6 }, (_, i) => {
              const coat = (page % 3) * 6 + i
              const p = home.seen.find((p) => p.kind === kind && p.coat === coat)
              const grade = rarity(home.tiers, coat)
              return (
                <figure key={coat}>
                  <div>{p ? <Print stage={stage} pet={p} /> : <b>?</b>}</div>
                  <figcaption>
                    {coats[coat][0]}
                    <small data-grade={grade}>{grade}</small>
                  </figcaption>
                </figure>
              )
            })}
          </div>
          <div className="paw-row">
            <button aria-label="Назад по альбому" disabled={!page} onClick={() => go(page - 1)}>
              <ChevronLeft />
            </button>
            {page + 1} / 9
            <button aria-label="Дальше по альбому" disabled={page === 8} onClick={() => go(page + 1)}>
              <ChevronRight />
            </button>
          </div>
        </article>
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
