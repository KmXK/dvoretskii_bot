import { useState, useEffect } from 'react'
import { motion as Motion } from 'framer-motion'
import {
  Check, Eye, LockKeyhole, MapPin, RotateCcw, Trophy, Vote,
} from 'lucide-react'
import confetti from 'canvas-confetti'
import Poster from './Poster'
import RoleCard from './RoleCard'

export function Rules() {
  return <div className="spy-stack">
    <p><b>Соберите 3–12 человек.</b> Ведущий выбирает число шпионов или режим «Случайно». В нём шпионов от одного до всех, число скрыто даже от ведущего.</p>
    <p><b>Один телефон.</b> После подтверждения карта больше недоступна. В сетевой комнате гости получают свои карты и голоса. Гостей можно добавить до старта.</p>
    <p><b>Роли.</b> Мирные видят одно и то же место. Шпионы не знают ни места, ни друг друга. Отвечайте так, чтобы вас приняли за своего.</p>
    <p><b>По очереди задавайте вопросы</b> в чате или вслух. Например, «Что ты взял с собой?» Не называйте место прямо. Обсуждайте сколько хотите. В сети к голосованию переходят по решению большинства. На одном телефоне голосование открывает ведущий.</p>
    <p><b>Голосуйте против одного игрока.</b> Выбывает тот, у кого больше голосов. В открытом режиме отметьте итог устного голосования. При равенстве голосуем повторно. При второй ничьей или если все выбывшие ушли до финального голосования, решает жребий.</p>
    <p><b>Если шпионов не осталось,</b> мирные за столом победили. Иначе игра продолжается. Последние двое сами завершают защиту, а выбывшие решают, кто уйдёт. Шпион побеждает, только если остаётся за столом один.</p>
  </div>
}

function WaitingFor({ room }) {
  const vote = room.phase === 'vote'
  const pending = room.roster.filter(p => !p.ready && (vote ? room.voters.includes(p.seat) : p.active))
  if (!pending.length) return null
  return <p className="spy-hint">{vote ? 'Ждём голос' : 'Ждём готовности'} · {pending.map(p => '№' + p.seat + ' ' + p.name).join(', ')}</p>
}

function Ballot({ room, act, busy, final, open = false }) {
  const [target, setTarget] = useState(null)
  const canVote = open || room.voters.includes(room.me)
  const options = room.roster.filter(p => p.active && (!room.runoff.length || room.runoff.includes(p.seat)))
  const done = room.roster.filter(p => p.ready && room.voters.includes(p.seat)).length
  return <>
    <h2><Vote /> {room.runoff.length ? 'Переголосование' : final ? 'Решение выбывших' : 'Кто шпион?'}</h2>
    <p>{open ? (final ? 'Выбывшие голосуют вслух против одного из финалистов.' : 'При ничьей проведите ещё один тур.') : !canVote ? (final ? 'Выбывшие решают, кто покинет игру.' : 'Сейчас голосуют игроки за столом.')
      : room.vote ? 'Ваш голос принят. Ждём остальных.' : 'Голос изменить нельзя.'}</p>
    <div className="spy-stack">
      {options.map(p => <button key={p.seat} className="spy-choice"
        aria-pressed={p.seat === (room.vote || target)}
        disabled={!canVote || !!room.vote || p.seat === room.me} onClick={() => setTarget(p.seat)}>
        <span className="spy-badge">{p.seat}</span>{p.name}
        {p.seat === (room.vote || target) && <Check size={19} className="ml-auto" />}
      </button>)}
    </div>
    {canVote && !room.vote && <button className="spy-main" disabled={busy || !target} onClick={() => act('vote', { target, seat: room.me })}>
      {open ? 'Исключить игрока' : 'Проголосовать против'}{target ? ' №' + target : '…'}
    </button>}
    {open && final && <button className="spy-alt" onClick={() => act('tie')}>
      {room.runoff.length ? 'Снова ничья · бросить жребий' : 'Ничья · переголосовать'}
    </button>}
    {!open && <WaitingFor room={room} />}
    {!open && <p className="spy-hint">Голосов · {done} из {room.voters.length}{!room.voters.length && ' · Решит жребий'}</p>}
  </>
}

function Finale({ room, act, busy }) {
  const winners = room.roster.filter(p => p.active)
  const draw = room.winner === 'draw'
  const spy = room.winner === 'spies'
  const won = winners.some(p => room.seats.includes(p.seat))
  useEffect(() => {
    if (!won) return
    const timer = setTimeout(() => {
      const styles = getComputedStyle(document.documentElement)
      const colors = ['--color-gold', '--color-gold-2', '--color-indigo'].map(key => styles.getPropertyValue(key).trim())
      confetti({ particleCount: 85, colors, spread: 90, origin: { y: .53 }, disableForReducedMotion: true })
    }, 420)
    return () => {
      clearTimeout(timer)
      confetti.reset()
    }
  }, [won])
  return <section className="spy-panel">
    <div className="spy-finale">
      <Poster compact />
      <Motion.div initial={{ y: 25, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ delay: .22 }}>
        <Trophy size={30} />
        <small>{draw ? 'Нет победителя' : spy ? 'Победа шпиона' : 'Победа мирных'}</small>
        <h2>{winners.map(p => p.name).join(', ')}</h2>
        <p>{room.summary}</p>
      </Motion.div>
    </div>
    <div className="spy-row"><h2><MapPin /> {room.location}</h2><span className="spy-tag">Шпионов · {room.roster.filter(p => p.spy).length}</span></div>
    {(room.local || room.me === room.host) ? <button className="spy-main" disabled={busy} onClick={() => act('reset')}>
      <RotateCcw size={17} /> Сыграть ещё
    </button> : <p className="spy-hint">Ведущий может открыть комнату для новой партии.</p>}
    <details>
      <summary>Как выбывали</summary>
      {room.events.map((event, i) => <p key={i} className="spy-hint mt-3">{event}</p>)}
    </details>
  </section>
}

function Handoff({ room, act, busy, final }) {
  const [unlocked, setUnlocked] = useState(false)
  const deal = room.phase === 'deal'
  const queue = room.seats.filter(s => deal || room.voters.includes(s))
  const player = room.roster.find(p => p.seat === room.turn)
  const index = queue.indexOf(room.turn)
  useEffect(() => {
    function hide() { setUnlocked(false) }
    document.addEventListener('visibilitychange', hide)
    return () => document.removeEventListener('visibilitychange', hide)
  }, [])
  if (!player) return <section className="spy-panel">
    <h2><Check /> {deal ? 'Карты просмотрены' : queue.length ? 'Голоса приняты' : 'Голосуют другие игроки'}</h2>
    <WaitingFor room={room} />
  </section>
  const personal = { ...room, me: player.seat }
  return <Motion.section className="spy-panel spy-pass" initial={{ y: 8, opacity: 0 }} animate={{ y: 0, opacity: 1 }}>
    <div className="spy-row">
      <small className="spy-label">{deal ? 'Раздача ролей' : room.runoff.length ? 'Переголосование' : 'Тайное голосование'}</small>
      <span className="spy-tag">{index + 1} из {queue.length}</span>
    </div>
    <div className="spy-progress" aria-hidden="true">
      {queue.map((seat, i) => <span className={i <= index ? 'filled' : ''} key={seat} />)}
    </div>
    {!deal && final && <p>Выбывшие выбирают, кого исключить из двух финалистов.</p>}
    {!deal && !!room.runoff.length && <p>Ничья. При повторном равенстве решит жребий.</p>}
    <h2 className="spy-recipient"><span className="spy-badge">{player.seat}</span>{player.name}</h2>
    {deal ? <RoleCard room={personal} me={player} act={act} busy={busy} pass />
      : unlocked ? <Ballot room={personal} act={(action, extra) => {
        setUnlocked(false)
        act(action, extra)
      }} busy={busy} final={final} />
      : <button className="spy-main" disabled={busy} onClick={() => setUnlocked(true)}><LockKeyhole size={16} /> Голосовать</button>}
  </Motion.section>
}

function SharedTalk({ room, act, busy, active, final }) {
  const speaker = active.find(p => p.seat === room.speaker)
  const owned = active.filter(p => room.seats.includes(p.seat))
  const count = active.filter(p => p.ready).length
  return <>
    <h2><Eye /> {final ? 'Последнее слово' : room.round === 1 ? 'Все роли розданы' : 'Обсуждение'}</h2>
    {room.local && <div className="spy-speaker">
      <small>{final ? 'Первым защищается' : 'Первый вопрос задаёт'}</small>
      <b>№{speaker.seat} · {speaker.name}</b>
    </div>}
    {final && <p>{room.local ? 'После защиты голосуют выбывшие.' : 'Сначала оба финалиста подтверждают готовность. Затем голосуют выбывшие.'}</p>}
    <p className="spy-hint">Шпионов в начале · {room.count || 'неизвестно'}</p>
    {room.local ? <button className="spy-main" onClick={() => act('begin')}><Vote size={18} /> Начать голосование</button>
      : owned.length ? <>
        <p>К голосованию · {count}/{Math.floor(active.length / 2) + 1}</p>
        {owned.map(p => <button key={p.seat} className="spy-choice" aria-pressed={p.ready} disabled={busy}
          onClick={() => act(p.ready ? 'unready' : 'ready', { seat: p.seat })}>
          <span className="spy-badge">{p.seat}</span> {p.name}
          <small className="ml-auto">{p.ready ? 'Отозвать' : 'Готов'}</small>
        </button>)}
      </> : <p>Все на этом телефоне выбыли. Оставайтесь до финального голосования.</p>}
  </>
}

export function Match({ data, me, act, busy }) {
  const { room } = data
  const active = room.roster.filter(p => p.active)
  const final = active.length === 2
  const support = active.filter(p => p.ready).length
  const required = Math.floor(active.length / 2) + 1
  const deal = room.phase === 'deal'
  const vote = room.phase === 'vote'
  const shared = room.seats.length > 1
  if (shared && (deal || (vote && (!room.local || room.secret)))) {
    return <Handoff key={room.stage + '-' + room.turn} room={room} act={act} busy={busy} final={final} />
  }
  if (room.phase === 'end') return <Finale room={room} act={act} busy={busy} />
  return <Motion.section key={room.stage} className="spy-panel" initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
    <div className="spy-row">
      <small className="spy-label">{deal ? 'Раздача ролей' : final ? 'Финал' : 'Раунд ' + room.round} · В игре {active.length}</small>
    </div>
    {room.events.length > 0 && <p className="spy-hint">Вне игры · {room.events.at(-1)}</p>}
    {vote ? <Ballot room={room} act={act} busy={busy} final={final} open={room.local} />
      : shared ? <SharedTalk room={room} act={act} busy={busy} active={active} final={final} /> : <>
      {!deal && <>
        <h2><Eye /> {final ? 'Последнее слово' : 'Обсуждение'}</h2>
        {final && <p>{room.local ? 'После защиты голосуют выбывшие.' : 'Сначала оба финалиста подтверждают готовность. Затем голосуют выбывшие.'}</p>}
        <p className="spy-hint">Шпионов в начале · {room.count || 'неизвестно'}</p>
      </>}
      {me.active ? <RoleCard room={room} act={act} busy={busy} me={me} /> : <p>Вы выбыли. Оставайтесь до финала, чтобы проголосовать.</p>}
      {!deal && me.active && <>
        <button className={me.ready ? 'spy-alt' : 'spy-main'} disabled={busy}
          onClick={() => act(me.ready ? 'unready' : 'ready')}>
          <Vote size={18} /> {me.ready ? 'Отозвать готовность' : final ? 'Защита окончена' : 'К голосованию'} · {support}/{required}
        </button>
        {!final && <p className="spy-hint">Голосование начнётся, когда большинство будет готово.</p>}
      </>}
    </>}
    {final && !vote && !room.local && <WaitingFor room={room} />}
    {!deal && <details><summary>Возможные места · {data.places.length}</summary><p className="spy-hint mt-3">{data.places.join(' · ')}</p></details>}
  </Motion.section>
}
