import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import GuessMap from './GuessMap'
import Panorama from './Panorama'

const primary = 'inline-block rounded-xl bg-gold px-5 py-3 font-bold text-black disabled:opacity-45'
const secondary = 'rounded-xl bg-spotify-gray px-4 py-3 font-semibold'
const panel = 'space-y-3 rounded-2xl border border-white/10 bg-spotify-gray p-4'
const fmt = n => n.toLocaleString('ru-RU')

function Health({ name, hp, rival }) {
  return <div className="min-w-0">
    <div className="flex flex-wrap justify-between gap-x-2 text-sm"><span className="truncate">{name}</span>
      <strong className="tabular-nums">{fmt(hp)} HP</strong></div>
    <div role="meter" aria-label={'Здоровье · ' + name} aria-valuemin={0} aria-valuemax={6000} aria-valuenow={hp}
      className="mt-1 h-2 overflow-hidden rounded-full bg-white/10">
      <div className={'h-full ' + (rival ? 'bg-orange-400' : 'bg-spotify-green')} style={{ width: hp / 60 + '%' }} />
    </div>
  </div>
}

function Round({ game, seconds, busy, submit, path }) {
  const [map, setMap] = useState(false)
  const [guess, setGuess] = useState(() => game.pin ? [game.pin.lat, game.pin.lon] : null)
  const [pinError, setPinError] = useState('')
  const revision = useRef(game.pin?.revision || 0)
  const round = game.number
  const select = useCallback(async point => {
    setGuess(point)
    setPinError('')
    const version = ++revision.current
    try {
      await api.post(path + '/pin', { round, lat: point[0], lon: point[1], revision: version })
    } catch (e) {
      if (revision.current === version && e.status !== 409) setPinError('Метка не сохранена. Подтверди ответ ещё раз.')
    }
  }, [path, round])
  const locked = game.locked
  return <section className="space-y-3">
    <div className="flex justify-between font-bold"><h2>Раунд {game.number} · ×{fmt(game.multiplier)}</h2>
      <span role="timer" className="tabular-nums">{seconds} с</span></div>
    <p role="status" className="text-sm text-spotify-text">{locked ? 'Метка принята. Ждём соперника.'
      : game.opponent_locked ? 'Соперник ответил. Успей поставить метку!' : 'Найди место съёмки на карте.'}</p>
    {!locked && (map ? <>
      <GuessMap mapsKey={game.maps_key} keyCount={game.maps_key_count} defaultPin={guess} onSelect={select} />
      <p className="text-sm text-spotify-text">Когда время выйдет, засчитаем последнюю поставленную метку.</p>
      {pinError && <p role="alert">{pinError}</p>}
      <div className="flex flex-wrap gap-2"><button className={primary} disabled={busy || !guess || !seconds}
        onClick={() => submit(guess)}>Подтвердить метку</button>
        <button className={secondary} onClick={() => setMap(false)}>К панораме</button></div>
    </> : <>
      <Panorama round={game.current} mapsKey={game.maps_key} keyCount={game.maps_key_count}
        onGuess={() => setMap(true)} countdown={seconds} />
      <button className={primary} onClick={() => setMap(true)}>Указать на карте</button>
    </>)}
  </section>
}

function Review({ game, seconds }) {
  const result = game.result
  const [answer] = useState(() => ({ target: result.target, ...result.mine }))
  function score(guess) {
    if (!guess) return 'время вышло · 0 очков'
    const distance = guess.distance_m < 1000 ? fmt(guess.distance_m) + ' м'
      : fmt(Math.round(guess.distance_m / 100) / 10) + ' км'
    return fmt(guess.points) + ' очк. · ' + distance
  }
  return <section className="space-y-3">
    <div className={panel}>
      <h2 className="text-xl font-bold">{result.settlement}</h2>
      <p className="text-sm text-spotify-text">{result.region} · Раунд {game.number}</p>
      <p>Ты · {score(result.mine)}<br />{game.opponent} · {score(result.opponent)}</p>
      <p className="font-bold">{result.damage ? (result.hit_me ? 'Ты теряешь ' : 'Урон сопернику · ') + fmt(result.damage) + ' HP' : 'Равный счёт · урона нет'}</p>
      {game.phase === 'review' && <p>Следующий раунд через <span role="timer">{seconds} с</span></p>}
    </div>
    <GuessMap mapsKey={game.maps_key} keyCount={game.maps_key_count} answer={answer} friend={result.opponent} />
  </section>
}

export default function DuelPage({ initial, path, navigate }) {
  const { mode, webApp } = useAuth()
  const [game, setGame] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copied, setCopied] = useState('')
  const [now, setNow] = useState(() => performance.now())
  const alive = useRef(true)
  const current = useRef(initial)
  const offset = useRef((initial.server_time || 0) * 1000 - now)
  const accept = useCallback(data => {
    const prev = current.current
    if (!alive.current || (data.server_time || 0) < (prev.server_time || 0)) return
    const tick = performance.now()
    const next = { ...data }
    if (data.number === prev.number && data.phase === prev.phase) {
      next.current = prev.current
      next.result = prev.result
    }
    current.current = next
    offset.current = (data.server_time || 0) * 1000 - tick
    setNow(tick)
    setGame(next)
    setError('')
  }, [])
  useEffect(() => {
    alive.current = true
    return () => { alive.current = false }
  }, [])
  useEffect(() => {
    if (game.phase === 'finished' || game.phase === 'invite') return
    let disposed = false
    let pending = false
    async function refresh() {
      if (document.hidden || pending) return
      pending = true
      try {
        const data = await api.get(path)
        if (!disposed) accept(data)
      } catch (e) { if (!disposed) setError(e.message) }
      finally { pending = false }
    }
    const timer = setInterval(refresh, 1200)
    document.addEventListener('visibilitychange', refresh)
    return () => { disposed = true; clearInterval(timer); document.removeEventListener('visibilitychange', refresh) }
  }, [game.phase, path, accept])
  useEffect(() => {
    if (game.phase !== 'round' && game.phase !== 'review') return
    const timer = setInterval(() => setNow(performance.now()), 250)
    return () => clearInterval(timer)
  }, [game.phase])
  async function action(suffix, body) {
    if (busy) return
    setBusy(true)
    try { accept(await api.post(path + suffix, body)) }
    catch (e) {
      if (e.status === 409 && suffix === '/guess') {
        try { accept(await api.get(path)) } catch (refreshError) { if (alive.current) setError(refreshError.message) }
      } else if (alive.current) setError(e.message)
    } finally { if (alive.current) setBusy(false) }
  }
  const seconds = Math.max(0, Math.ceil((game.deadline * 1000 - now - offset.current) / 1000))
  const invite = game.invite_url || window.location.href
  const share = 'https://t.me/share/url?' + new URLSearchParams({ url: invite, text: 'Сыграем в дуэль по Беларуси? Победителю 50 🐵.' })
  return <main className="mx-auto max-w-3xl space-y-4 px-4 py-6">
    <button className="text-sm text-gold underline" onClick={() => navigate({})}>К выбору режима</button>
    <h1 className="text-2xl font-extrabold">Дуэль по Беларуси</h1>
    {error && <p role="alert" className="text-rose-400">{error}</p>}
    {['invite', 'lobby'].includes(game.phase) ? <section className={panel}>
      <h2 className="text-xl font-bold">{game.can_join ? game.opponent + ' приглашает на дуэль'
        : game.opponent ? 'Ждём второго игрока в комнате' : 'Ждём соперника'}</h2>
      <p>У каждого 6 000 HP. Вы увидите одну панораму и получите до минуты на ответ. После первой метки у второго игрока останется до 15 секунд. Разница очков снимает здоровье. Победителю 50 🐵.</p>
      {game.can_join ? <button className={primary} disabled={busy} onClick={() => action('/join')}>Принять приглашение</button>
        : !game.opponent && <div className="flex flex-wrap items-center gap-3">
          <a className={primary} href={share} target="_blank" rel="noreferrer" onClick={e => {
            if (mode === 'miniapp' && webApp?.openTelegramLink) { e.preventDefault(); webApp.openTelegramLink(share) }
          }}>Отправить в чат Telegram</a>
          <button className="underline" onClick={async () => {
            try { await navigator.clipboard.writeText(invite); setCopied('Ссылка скопирована') } catch { setCopied(invite) }
          }}>Скопировать ссылку</button>
          {copied && <span className="break-all" role="status">{copied}</span>}
        </div>}
      {!game.can_join && <p className="text-sm text-spotify-text">Оставь комнату открытой. Когда оба будут здесь, раунд начнётся автоматически.</p>}
    </section> : <>
      <div className="grid grid-cols-2 gap-5 rounded-2xl bg-spotify-gray p-4">
        <Health name="Ты" hp={game.hp} /><Health name={game.opponent} hp={game.opponent_hp} rival />
      </div>
      {game.phase === 'round' && <Round key={game.number} game={game} seconds={seconds} busy={busy} path={path}
        submit={guess => action('/guess', { round: game.number, lat: guess[0], lon: guess[1] })} />}
      {game.phase === 'finished' && <section className={panel}>
        <h2 className="text-xl font-bold">{game.hp === 0 ? 'Победил соперник' : game.opponent_hp === 0 ? 'Ты победил!' : 'Дуэль завершена без победителя'}</h2>
        <p>{game.reward ? 'На баланс начислено ' + game.reward + ' 🐵' : game.hp > 0 && game.opponent_hp > 0 ? 'Два раунда подряд прошли без ответов.' : 'Твоё здоровье закончилось.'}</p>
      </section>}
      {game.result && <Review key={game.number} game={game} seconds={seconds} />}
    </>}
    <footer className="text-xs text-spotify-text"><a className="underline" href="https://www.openstreetmap.org/copyright">Точки © OpenStreetMap</a>
      {' · '}<a className="underline" href="https://yandex.ru/legal/maps_termsofuse/">Условия Яндекс Карт</a></footer>
  </main>
}
