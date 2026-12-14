import { useState, useEffect } from 'react'
import { motion as Motion } from 'framer-motion'
import {
  Check, Eye, EyeOff, Fingerprint, MapPin, RotateCcw, ScanFace, Timer, Trophy, Vote,
} from 'lucide-react'
import confetti from 'canvas-confetti'
import Poster from './Poster'

export function Rules() {
  return <div className="spy-stack">
    <p><b>Соберите 3–12 человек.</b> Ведущий выбирает число шпионов или режим «Случайно». В нём шпионов от одного до всех, число скрыто даже от ведущего.</p>
    <p><b>Посмотрите свою карту.</b> Мирные видят одно и то же место. Шпионы не знают ни места, ни друг друга. Отвечайте так, чтобы вас приняли за своего.</p>
    <p><b>По очереди задавайте вопросы</b> в чате или вслух. Например, «Что ты взял с собой?» Не называйте место прямо. Большинство может закончить обсуждение досрочно.</p>
    <p><b>Голосуйте против одного игрока.</b> Выбывает тот, у кого больше голосов. При равенстве голосуем повторно. При второй ничьей или отсутствии голосов решает жребий.</p>
    <p><b>Если шпионов не осталось,</b> мирные за столом победили. Иначе игра продолжается. У последних двоих минута на защиту, а выбывшие решают, кто уйдёт. Шпион побеждает, только если остаётся за столом один.</p>
  </div>
}

function Clock({ data }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const interval = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(interval)
  }, [])
  const left = Math.max(0, Math.ceil(data.room.remaining + (data.received - now) / 1000))
  return <span role="timer" className={'spy-clock ' + (left < 11 ? 'text-rose-400' : 'spy-accent')}>
    <Timer size={16} /> {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}
  </span>
}

function Card({ room, act, busy, me }) {
  const [shown, setShown] = useState(false)
  const [seen, setSeen] = useState(false)
  const deal = room.phase === 'deal'
  useEffect(() => {
    function hide() { setShown(false) }
    document.addEventListener('visibilitychange', hide)
    return () => document.removeEventListener('visibilitychange', hide)
  }, [])
  return <>
    <Motion.button initial={deal ? { rotate: -8, scale: .8, opacity: 0 } : false}
      animate={{ rotate: 0, scale: 1, opacity: 1 }} transition={{ type: 'spring', stiffness: 280, damping: 20 }}
      className={'spy-card' + (deal ? '' : ' short')} aria-pressed={shown}
      aria-label={shown ? 'Скрыть роль' : 'Открыть роль'} onClick={() => { setSeen(true); setShown(!shown) }}>
      <span className="spy-flip">
        <span className="spy-back" aria-hidden={shown}>
          <Fingerprint size={deal ? 65 : 28} strokeWidth={1.3} />
          <span>{deal ? 'Коснитесь карты' : 'Посмотреть свою роль'}</span>
          {deal && <small>Досье №{String(room.me).padStart(2, '0')} · Только для вас</small>}
        </span>
        <span className="spy-front" aria-hidden={!shown}>
          {room.spy ? <ScanFace size={30} /> : <MapPin size={30} />}
          <span>{room.spy ? 'Вы шпион' : room.location}</span>
          <small>{room.spy ? 'Узнайте место по ответам мирных' : 'Вы мирный · Не называйте место'}</small>
          {deal && <small className="flex items-center gap-1"><EyeOff size={14} /> Нажмите, чтобы скрыть</small>}
        </span>
      </span>
    </Motion.button>
    {deal && <button className="spy-main" disabled={busy || me.ready || !seen} onClick={() => {
      setShown(false)
      act('ready')
    }}><Check size={18} /> {me.ready ? 'Ждём остальных' : 'Я запомнил роль'}</button>}
  </>
}

function Ballot({ room, act, busy, final }) {
  const [target, setTarget] = useState(null)
  const canVote = room.voters.includes(room.me)
  const options = room.roster.filter(p => p.active && (!room.runoff.length || room.runoff.includes(p.seat)))
  const done = room.roster.filter(p => p.ready).length
  return <>
    <h2><Vote /> {room.runoff.length ? 'Переголосование' : final ? 'Решение выбывших' : 'Кто шпион?'}</h2>
    <p>{!canVote ? (final ? 'Выбывшие решают, кто покинет игру.' : 'Сейчас голосуют игроки за столом.')
      : room.vote ? 'Ваш голос принят. Ждём остальных.' : 'Выберите, кто покинет игру. Голос изменить нельзя.'}</p>
    <div className="spy-stack">
      {options.map(p => <button key={p.seat} className="spy-choice"
        aria-pressed={p.seat === (room.vote || target)}
        disabled={!canVote || !!room.vote || p.seat === room.me} onClick={() => setTarget(p.seat)}>
        <span className="spy-badge">{p.seat}</span>{p.name}
        {p.seat === (room.vote || target) && <Check size={19} className="ml-auto" />}
      </button>)}
    </div>
    {canVote && !room.vote && <button className="spy-main" disabled={busy || !target} onClick={() => act('vote', { target })}>
      Проголосовать против{target ? ' №' + target : '…'}
    </button>}
    <p className="spy-hint">Голосов · {done} из {room.voters.length}{!room.voters.length && ' · Решит жребий'}</p>
  </>
}

function Finale({ room, act, busy }) {
  const winners = room.roster.filter(p => p.active)
  const spy = room.winner === 'spies'
  const won = winners.some(p => p.seat === room.me)
  useEffect(() => {
    if (!won) return
    const timer = setTimeout(() => {
      const styles = getComputedStyle(document.documentElement)
      const colors = ['--color-gold', '--color-gold-2', '--color-indigo'].map(key => styles.getPropertyValue(key).trim())
      confetti({ particleCount: 85, colors, spread: 90, origin: { y: .53 }, disableForReducedMotion: true })
    }, 420)
    return () => clearTimeout(timer)
  }, [won])
  return <section className="spy-panel">
    <div className="spy-finale">
      <Poster compact />
      <Motion.div initial={{ y: 25, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ delay: .22 }}>
        <Trophy size={30} />
        <small>{spy ? 'Победа шпиона' : 'Победа мирных'}</small>
        <h2>{winners.map(p => p.name).join(', ')}</h2>
        <p>{room.summary}</p>
      </Motion.div>
    </div>
    <div className="spy-row"><h2><MapPin /> {room.location}</h2><span className="spy-tag">Шпионов · {room.roster.filter(p => p.spy).length}</span></div>
    {room.me === room.host ? <button className="spy-main" disabled={busy} onClick={() => act('reset')}>
      <RotateCcw size={17} /> Сыграть ещё
    </button> : <p className="spy-hint">Ведущий может открыть комнату для новой партии.</p>}
    <h2>Как выбывали</h2>
    {room.events.map((event, i) => <p key={i} className="spy-hint">{event}</p>)}
  </section>
}

export function Match({ data, me, act, busy }) {
  const { room } = data
  const active = room.roster.filter(p => p.active)
  const final = active.length === 2
  const deal = room.phase === 'deal'
  const vote = room.phase === 'vote'
  if (room.phase === 'end') return <Finale room={room} act={act} busy={busy} />
  return <Motion.section key={room.stage} className="spy-panel" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
    <div className="spy-row">
      <small className="spy-label">{deal ? 'Раздача ролей' : final ? 'Финал' : 'Раунд ' + room.round} · В игре {active.length}</small>
      <Clock data={data} />
    </div>
    {room.events.length > 0 && <p className="spy-hint">Вне игры · {room.events.at(-1)}</p>}
    {vote ? <Ballot room={room} act={act} busy={busy} final={final} /> : <>
      {!deal && <>
        <h2><Eye /> {final ? 'Последнее слово' : 'Обсуждение'}</h2>
        <p>{final ? 'У двоих осталась минута на защиту. Затем выбывшие проголосуют против одного из них.'
          : 'Задавайте друг другу вопросы. Не называйте место вслух.'}</p>
        <p className="spy-hint">Шпионов в начале · {room.count || 'неизвестно'}</p>
      </>}
      {me.active ? <Card room={room} act={act} busy={busy} me={me} /> : <p>Вы выбыли. Оставайтесь до финала, чтобы проголосовать.</p>}
      {!deal && me.active && <button className="spy-main" disabled={busy || me.ready} onClick={() => act('ready')}>
        <Vote size={18} /> {me.ready ? 'Ждём большинство' : 'К голосованию'} · {active.filter(p => p.ready).length}/{Math.floor(active.length / 2) + 1}
      </button>}
    </>}
    {!deal && <details><summary>Возможные места · {data.places.length}</summary><p className="spy-hint mt-3">{data.places.join(' · ')}</p></details>}
  </Motion.section>
}
