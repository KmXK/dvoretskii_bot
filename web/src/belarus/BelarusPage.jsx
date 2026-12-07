import { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Flag, MapPin, Share2, Users } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import Panorama from './Panorama'
import DuelPage from './DuelPage'
import GuessMap from './GuessMap'
import Leaderboard from './Leaderboard'

const primary = 'rounded-xl bg-gold px-5 py-3 font-bold text-black disabled:opacity-45'
const secondary = 'rounded-xl bg-spotify-gray px-4 py-3 font-semibold text-white'
const fmt = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 1 })
function distance(meters) {
  return meters < 1000 ? meters + ' м' : fmt.format(meters / 1000) + ' км'
}

export default function BelarusPage() {
  const [params, setParams] = useSearchParams()
  const duel = params.get('duel')
  const solo = params.get('solo')
  const kind = duel ? 'duel' : solo ? 'solo' : 'daily'
  const id = duel || solo
  const code = kind === 'daily' ? params.get('challenge') : null
  return <Game key={[kind, id, code].join('/')} kind={kind} id={id} code={code} navigate={setParams} />
}

function Game({ kind, id, code, navigate }) {
  const { mode, webApp } = useAuth()
  const daily = kind === 'daily'
  const duel = kind === 'duel'
  const path = id ? '/api/belarus/matches/' + encodeURIComponent(id) : '/api/belarus/today'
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
      const data = await api.get(path)
      if (!active.current || current !== generation.current) return
      setDay(data)
      setScreen(data.answers?.length ? 'review' : 'intro')
      setReview(Math.max(0, (data.answers?.length || 0) - 1))
      setError('')
      setGuess(null)
      setShareFallback('')
    } catch (e) { if (active.current && current === generation.current) setError(e.message) }
  }, [path])
  useEffect(() => {
    active.current = true
    void load()
    return () => { active.current = false }
  }, [load])
  const stamp = day?.date
  useEffect(() => {
    if (!stamp || !daily) return
    const midnight = Date.parse(stamp + 'T00:00:00+03:00') + 86400000
    const refresh = () => { if (Date.now() >= midnight && !document.hidden) void load() }
    const timer = setTimeout(refresh, Math.max(100, midnight - Date.now() + 100))
    document.addEventListener('visibilitychange', refresh)
    return () => { clearTimeout(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [stamp, daily, load])
  const complete = day?.current === null
  const polling = duel && !day?.phase && !day?.can_join && !day?.duel_finished && (day?.waiting_for_guest || complete)
  useEffect(() => {
    if (!polling) return
    let live = true
    let pending = false
    async function refresh() {
      if (document.hidden || pending) return
      pending = true
      try {
        const data = await api.get(path)
        if (live) setDay(previous => {
          if (previous.duel_finished || previous.answers.length !== data.answers.length) return previous
          return { ...previous, waiting_for_guest: data.waiting_for_guest, opponent: data.opponent,
            duel_finished: data.duel_finished, opponent_answers: data.opponent_answers,
            opponent_score: data.opponent_score, reward: data.reward }
        })
      } catch (e) { if (live) setError(e.message) }
      finally { pending = false }
    }
    const timer = setInterval(refresh, 4500)
    document.addEventListener('visibilitychange', refresh)
    return () => { live = false; clearInterval(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [polling, path])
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
      const data = await api.post(daily ? '/api/belarus/guess' : path + '/guess', {
        date: day.date, round: day.current.number, lat: guess[0], lon: guess[1],
      })
      if (!active.current || version !== generation.current) return
      setDay(prev => ({ ...prev, ...data }))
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
    const text = invite ? 'Я прошёл «Беларусь дня». Сыграй сегодня и сравни наши метки.'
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

  async function startGame(nextKind) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const match = await api.post('/api/belarus/new/' + nextKind)
      if (active.current) navigate({ [nextKind]: match.id })
    } catch (e) { if (active.current) setError(e.message) }
    finally { if (active.current) setBusy(false) }
  }

  async function join() {
    setBusy(true)
    try {
      const data = await api.post(path + '/join')
      if (active.current) { setDay(data); setError(''); setScreen('panorama') }
    } catch (e) { if (active.current) setError(e.message) }
    finally { if (active.current) setBusy(false) }
  }

  const inviteUrl = day?.invite_url || new URL('/belarus?duel=' + encodeURIComponent(id || ''), window.location.origin).href
  const telegramShare = 'https://t.me/share/url?' + new URLSearchParams({
    url: inviteUrl, text: 'Сыграем в дуэль по Беларуси? Три панорамы, победителю 50 🐵.',
  })
  const answer = day?.answers?.[review]
  const friend = duel ? day?.opponent_answers?.[review] : complete && !challenge?.own ? challenge?.answers?.[review] : null
  let resultTitle = daily ? 'Сегодняшняя игра завершена' : 'Партия завершена'
  if (duel && complete) {
    if (!day.duel_finished) resultTitle = 'Твои ответы сохранены'
    else if (day.score === day.opponent_score) resultTitle = 'Ничья'
    else resultTitle = day.score > day.opponent_score ? 'Ты победил!' : 'Победил соперник'
  }
  function seePanorama() { setError(''); setGuess(null); setScreen('panorama') }
  if (duel && day?.phase) return <DuelPage initial={day} path={path} navigate={navigate} />
  return <main className="mx-auto max-w-3xl space-y-4 px-4 py-6">
    <header className="flex items-center gap-3">
      <span className="grid size-12 place-items-center rounded-2xl bg-gold-soft text-gold"><Flag /></span>
      <div><h1 className="text-2xl font-extrabold tracking-tight">{daily ? 'Беларусь дня' : duel ? 'Дуэль по Беларуси' : 'Свободная игра'}</h1>
        {stamp && <p className="text-sm text-spotify-text">{new Date(stamp + 'T12:00:00Z').toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' })} · Три места на карте</p>}</div>
    </header>
    {!daily && <button className="text-sm text-gold underline" onClick={() => navigate({})}>К выбору режима</button>}
    {daily && day && <section className="flex flex-wrap gap-2" aria-label="Режимы игры">
      <button className={secondary} disabled={busy} onClick={() => startGame('solo')}>Свободная игра</button>
      <button className={secondary} disabled={busy} onClick={() => startGame('duel')}>Создать дуэль</button>
    </section>}
    {daily && day?.duels?.length > 0 && <details className="rounded-xl bg-spotify-gray p-3">
      <summary className="cursor-pointer">Мои дуэли ({day.duels.length})</summary>
      <ul>{day.duels.map(d => <li key={d.id}><button className="py-2 text-gold underline"
        onClick={() => navigate({ duel: d.id })}>{d.opponent || 'Ожидает соперника'}{d.finished && ' · результат'}</button></li>)}</ul>
    </details>}
    {duel && day?.can_join && <section className="space-y-3 rounded-xl bg-spotify-gray p-4">
      <h2 className="text-xl font-bold">{day.opponent} приглашает на дуэль</h2>
      <p>У вас будут три одинаковые панорамы. Кто наберёт больше очков, получит 50 🐵. При ничьей награды нет.</p>
      <button className={primary} disabled={busy} onClick={join}>Принять приглашение</button>
    </section>}
    {duel && day?.waiting_for_guest && <section className="space-y-2 rounded-xl bg-spotify-gray p-4">
      <h2 className="font-bold">Пригласи соперника</h2>
      <p className="text-sm text-spotify-text">Место займёт первый, кто примет приглашение. Можно начать партию уже сейчас.</p>
      <a className="inline-block rounded-xl bg-gold px-4 py-2 font-bold text-black" href={telegramShare} target="_blank" rel="noreferrer"
        onClick={e => { if (mode === 'miniapp' && webApp?.openTelegramLink) { e.preventDefault(); webApp.openTelegramLink(telegramShare) } }}>
        Отправить в чат Telegram</a>
      <button className="ml-3 text-sm underline" onClick={async () => {
        try { await navigator.clipboard.writeText(inviteUrl); setShareFallback('Ссылка скопирована') }
        catch { setShareFallback(inviteUrl) }
      }}>Скопировать ссылку</button>
      {shareFallback && <p className="select-all break-all text-sm" role="status">{shareFallback}</p>}
    </section>}
    {duel && day?.opponent && !day.can_join && <p className="text-sm">Соперник · {day.opponent}</p>}
    {error && <div role="alert" className="rounded-xl bg-rose-500/10 p-3 text-sm text-rose-400">{error}
      {!day && <button className="ml-3 underline" onClick={load}>Повторить</button>}</div>}
    {!day && !error && <p>Загружаем задание…</p>}
    {challenge && !challenge.own && <p className="rounded-xl bg-indigo-soft p-3 text-sm">
      {challenge.error || (complete ? 'Вызов друга · сравнение меток по раундам' : 'Друг приглашает сыграть. Его метки откроются после третьего раунда.')}</p>}
    {day && !day.can_join && <>
      {screen === 'intro' && <section className="space-y-4 rounded-2xl border border-white/5 bg-spotify-gray p-5">
        <h2 className="text-xl font-bold">Узнаешь Беларусь с улицы?</h2>
        <p className="text-spotify-text">Осмотрись на панораме и поставь метку там, где начался обзор. {daily ? 'У всех сегодня три одинаковых места. За партию — от 25 до 75 🐵.' : duel ? 'У обоих игроков три одинаковых места. Победитель получит 50 🐵.' : 'Три случайных места за партию. Играй сколько хочешь и набирай до 3 000 очков за партию.'}</p>
        <button className={primary} onClick={seePanorama}>Начать игру</button>
      </section>}
      {(screen === 'panorama' || screen === 'guess') && day.current && <section className="space-y-3">
        <div className="flex justify-between font-semibold"><span>Раунд {day.current.number} из 3</span><span className="text-gold">{day.score} очк.</span></div>
        {screen === 'panorama' ? <>
          <Panorama key={day.date + day.current.number} round={day.current} mapsKey={day.maps_key} keyCount={day.maps_key_count} onGuess={() => setScreen('guess')} />
          <button className={primary} onClick={() => setScreen('guess')}>Указать на карте</button>
        </> : <>
          <GuessMap mapsKey={day.maps_key} keyCount={day.maps_key_count} onSelect={setGuess} />
          <p className="text-sm text-spotify-text">Коснись карты, чтобы поставить или передвинуть метку.</p>
          <div className="flex flex-wrap gap-2"><button className={primary} disabled={!guess || busy} onClick={submit}>{busy ? 'Сохраняем…' : 'Подтвердить метку'}</button>
            <button className={secondary} disabled={busy} onClick={seePanorama}>К панораме</button></div>
        </>}
      </section>}
      {screen === 'review' && answer && <section className="space-y-3">
        {complete && <div className="rounded-2xl border border-white/5 bg-gold-soft p-5">
          <h2 className="text-xl font-bold">{resultTitle}</h2>
          <p className="mt-2 text-3xl font-extrabold tabular-nums">{day.score.toLocaleString('ru-RU')} <small className="text-base text-spotify-text">/ 3 000</small></p>
          {duel && <p className="mt-1 text-sm">{day.duel_finished ? 'Счёт соперника · ' + day.opponent_score : 'Ждём результата соперника. Можно вернуться через «Мои дуэли».'}</p>}
          {day.reward > 0 && <p className="mt-1 text-sm text-spotify-green">На баланс начислено {day.reward} 🐵</p>}
        </div>}
        {complete && <div className="flex flex-wrap gap-2">{day.answers.map((_, i) => <button key={i} aria-pressed={i === review}
          className={'rounded-lg px-3 py-2 text-sm ' + (i === review ? 'bg-gold-soft text-gold' : 'bg-spotify-gray')} onClick={() => setReview(i)}>Раунд {i + 1}</button>)}</div>}
        <h2 className="flex items-center gap-2 text-xl font-bold"><MapPin size={20} />{answer.settlement}</h2>
        <p className="text-sm text-spotify-text">{answer.region} · Твоя ошибка {distance(answer.distance_m)} · {answer.points} очк.
          {friend && <> · У друга {distance(friend.distance_m)} и {friend.points} очк.</>}</p>
        <GuessMap mapsKey={day.maps_key} keyCount={day.maps_key_count} answer={answer} friend={friend} />
        {day.current ? <button className={primary} onClick={seePanorama}>Следующий раунд</button> : !daily ? (
          !day.waiting_for_guest && <button className={primary} disabled={busy} onClick={() => startGame(kind)}>{duel ? 'Новая дуэль' : 'Играть ещё'}</button>
        ) : <>
          <div className="flex flex-wrap gap-2"><button className={primary} onClick={() => share(false)}><Share2 className="mr-2 inline" size={16} />Поделиться итогом</button>
            <button className={secondary} onClick={() => share(true)}><Users className="mr-2 inline" size={16} />Сравнить игру дня</button></div>
          {shareFallback && <p role="status" className="select-all break-all text-sm text-spotify-text">{shareFallback}</p>}
        </>}
      </section>}
      {daily && <Leaderboard gameDate={stamp} completed={complete} />}
      <footer className="text-xs text-spotify-text"><a className="underline" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">Точки © OpenStreetMap</a>
        {' · '}<a className="underline" href="https://yandex.ru/legal/maps_termsofuse/" target="_blank" rel="noreferrer">Условия Яндекс Карт</a></footer>
    </>}
  </main>
}
