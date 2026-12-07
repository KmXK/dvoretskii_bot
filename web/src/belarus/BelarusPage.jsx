import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Flag, MapPin, Share2, Users } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import Panorama from './Panorama'
import GuessMap from './GuessMap'
import Leaderboard from './Leaderboard'

const primary = 'rounded-xl bg-gold px-5 py-3 font-bold text-black disabled:opacity-45'
const secondary = 'rounded-xl bg-spotify-gray px-4 py-3 font-semibold text-white'
const fmt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
function distance(meters) {
  return meters < 1000 ? meters + ' м' : fmt.format(meters / 1000) + ' км'
}

export default function BelarusPage() {
  const { mode, webApp } = useAuth()
  const [params] = useSearchParams()
  const code = params.get('challenge')
  const [day, setDay] = useState(null)
  const [screen, setScreen] = useState('intro')
  const [guess, setGuess] = useState(null)
  const [review, setReview] = useState(0)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [shareFallback, setShareFallback] = useState('')
  const [comparison, setComparison] = useState(null)
  const active = useRef(true)
  const generation = useRef(0)
  const load = useCallback(async () => {
    const current = ++generation.current
    try {
      const data = await api.get('/api/belarus/today')
      if (!active.current || current !== generation.current) return
      setDay(data)
      setScreen(data.answers.length ? 'review' : 'intro')
      setReview(Math.max(0, data.answers.length - 1))
      setError('')
      setGuess(null)
      setShareFallback('')
    } catch (e) { if (active.current && current === generation.current) setError(e.message) }
  }, [])
  useEffect(() => {
    active.current = true
    void load()
    return () => { active.current = false }
  }, [load])
  const stamp = day?.date
  useEffect(() => {
    if (!stamp) return
    const midnight = Date.parse(stamp + 'T00:00:00+03:00') + 86400000
    const refresh = () => { if (Date.now() >= midnight && !document.hidden) void load() }
    const timer = setTimeout(refresh, Math.max(100, midnight - Date.now() + 100))
    document.addEventListener('visibilitychange', refresh)
    return () => { clearTimeout(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [stamp, load])
  const complete = Boolean(day?.reward)
  useEffect(() => {
    if (!code || !stamp) return
    let live = true
    api.get('/api/belarus/challenge/' + encodeURIComponent(code))
      .then(data => { if (live) setComparison({ code, stamp, ...data }) })
      .catch(e => { if (live) setComparison({ code, stamp, error: e.message }) })
    return () => { live = false }
  }, [code, stamp, complete])

  const challenge = comparison?.code === code && comparison?.stamp === stamp ? comparison : null
  async function submit() {
    if (!guess || !day.current || busy) return
    const version = generation.current
    setBusy(true)
    setError('')
    try {
      const data = await api.post('/api/belarus/guess', {
        date: day.date, round: day.current.number, lat: guess[0], lon: guess[1],
      })
      if (!active.current || version !== generation.current) return
      setDay(data)
      setReview(data.answers.length - 1)
      setScreen('review')
      setGuess(null)
    } catch (e) {
      if (e.status === 409) await load()
      if (active.current) setError(e.message)
    } finally { if (active.current) setBusy(false) }
  }

  async function share(invite) {
    const link = new URL('/belarus', window.location.origin)
    if (invite) link.searchParams.set('challenge', day.share_code)
    const best = Math.min(...day.answers.map(a => a.distance_m))
    const text = invite ? 'Бросаю вызов в «Беларуси дня»! Сыграй сегодня и сравни наши метки.'
      : 'Беларусь дня · ' + day.score + '/3000 · лучший раунд ' + distance(best) + ' 🐵'
    if (mode === 'miniapp' && webApp?.openTelegramLink) {
      webApp.openTelegramLink('https://t.me/share/url?' + new URLSearchParams({ url: link.href, text }))
      return
    }
    try {
      if (navigator.share) await navigator.share({ text, url: link.href })
      else {
        await navigator.clipboard.writeText(text + '\n' + link.href)
        setShareFallback('Скопировано')
      }
    } catch (e) { if (e.name !== 'AbortError') setShareFallback(text + '\n' + link.href) }
  }

  const answer = day?.answers[review]
  const friend = complete && !challenge?.own ? challenge?.answers?.[review] : null
  function seePanorama() { setError(''); setGuess(null); setScreen('panorama') }
  return <main className="mx-auto max-w-3xl space-y-4 px-4 py-6">
    <header className="flex items-center gap-3">
      <span className="grid size-12 place-items-center rounded-2xl bg-gold-soft text-gold"><Flag /></span>
      <div><h1 className="text-2xl font-extrabold tracking-tight">Беларусь дня</h1>
        {stamp && <p className="text-sm text-spotify-text">{new Date(stamp + 'T12:00:00Z').toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })} · Три места на карте</p>}</div>
    </header>
    {error && <div role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-400">{error}
      {!day && <button className="ml-3 underline" onClick={load}>Повторить</button>}</div>}
    {!day && !error && <p>Загружаем задание…</p>}
    {challenge && !challenge.own && <p className="rounded-xl bg-indigo-soft p-3 text-sm">
      {challenge.error || (complete ? 'Вызов друга · сравнение меток по раундам' : 'Друг приглашает сыграть. Его метки откроются после третьего раунда.')}</p>}
    {day && <>
      {screen === 'intro' && <section className="space-y-4 rounded-2xl border border-white/5 bg-spotify-gray p-5">
        <h2 className="text-xl font-bold">Узнаешь Беларусь с улицы?</h2>
        <p className="text-spotify-text">Осмотрись на панораме и поставь метку там, где начался обзор. У всех сегодня три одинаковых места. За точность — до 3 000 очков, за партию — от 5 до 15 🐵.</p>
        <button className={primary} onClick={seePanorama}>Начать игру</button>
      </section>}
      {(screen === 'panorama' || screen === 'guess') && day.current && <section className="space-y-3">
        <div className="flex justify-between font-semibold"><span>Раунд {day.current.number} из 3</span><span className="text-gold">{day.score} очк.</span></div>
        {screen === 'panorama' ? <>
          <Panorama key={day.date + day.current.number} round={day.current} mapsKey={day.maps_key} onGuess={() => setScreen('guess')} />
          <button className={primary} onClick={() => setScreen('guess')}>Указать на карте</button>
        </> : <>
          <GuessMap mapsKey={day.maps_key} onSelect={setGuess} />
          <p className="text-sm text-spotify-text">Коснись карты, чтобы поставить или передвинуть метку.</p>
          <div className="flex flex-wrap gap-2"><button className={primary} disabled={!guess || busy} onClick={submit}>{busy ? 'Сохраняем…' : 'Подтвердить метку'}</button>
            <button className={secondary} disabled={busy} onClick={seePanorama}>К панораме</button></div>
        </>}
      </section>}
      {screen === 'review' && answer && <section className="space-y-3">
        {complete && <div className="rounded-2xl border border-white/5 bg-gold-soft p-5">
          <h2 className="text-xl font-bold">Сегодняшняя игра завершена</h2>
          <p className="mt-2 text-3xl font-extrabold tabular-nums">{day.score.toLocaleString('ru-RU')} <small className="text-base text-spotify-text">/ 3 000</small></p>
          <p className="mt-1 text-sm text-spotify-green">На баланс начислено {day.reward} 🐵</p>
        </div>}
        {complete && <div className="flex flex-wrap gap-2">{day.answers.map((_, i) => <button key={i} aria-pressed={i === review}
          className={'rounded-lg px-3 py-2 text-sm ' + (i === review ? 'bg-gold-soft text-gold' : 'bg-spotify-gray')} onClick={() => setReview(i)}>Раунд {i + 1}</button>)}</div>}
        <h2 className="flex items-center gap-2 text-xl font-bold"><MapPin size={20} />{answer.settlement}</h2>
        <p className="text-sm text-spotify-text">{answer.region} · Твоя ошибка {distance(answer.distance_m)} · {answer.points} очк.
          {friend && <> · У друга {distance(friend.distance_m)} и {friend.points} очк.</>}</p>
        <GuessMap mapsKey={day.maps_key} answer={answer} friend={friend} />
        {day.current ? <button className={primary} onClick={seePanorama}>Следующий раунд</button> : <>
          <div className="flex flex-wrap gap-2"><button className={primary} onClick={() => share(false)}><Share2 className="mr-2 inline" size={16} />Поделиться итогом</button>
            <button className={secondary} onClick={() => share(true)}><Users className="mr-2 inline" size={16} />Бросить вызов другу</button></div>
          {shareFallback && <p role="status" className="select-all break-all text-sm text-spotify-text">{shareFallback}</p>}
        </>}
      </section>}
      <Leaderboard gameDate={stamp} completed={complete} />
      <footer className="text-xs text-spotify-text"><a className="underline" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">Точки © OpenStreetMap</a>
        {' · '}<a className="underline" href="https://yandex.ru/legal/maps_termsofuse/" target="_blank" rel="noreferrer">Условия Яндекс Карт</a></footer>
    </>}
  </main>
}
