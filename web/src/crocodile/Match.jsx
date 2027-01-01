import Dropdown from '../components/Dropdown'
import { useState, useEffect, useRef } from 'react'
import { Check, Drama, FastForward, Trophy } from 'lucide-react'
import { challenges } from './decks'
import { actorIndex } from './local'
import Poster from './Poster'

function Clock({ deadline, seconds }) {
  const [now, set] = useState(Date.now)
  useEffect(() => {
    const id = setInterval(() => set(Date.now()), 100)
    return () => clearInterval(id)
  }, [])
  const left = Math.max(0, deadline - now)
  const n = Math.ceil(left / 1000)
  return <div className={'cr-clock' + (n <= 10 ? ' urgent' : '')}>
    {Math.floor(n/60)}:{String(n%60).padStart(2, '0')}
    <div><i style={{ width: Math.min(100, left/seconds/10) + '%' }}/></div>
  </div>
}

function targets(r, last) {
  const actor = actorIndex(r)
  return r.scores.map((_, i) => i).filter(i => r.mode === 'solo' ? i !== actor : last || i === actor)
}

function Turn({ r, act, names, busy }) {
  const start = useRef(null)
  const last = r.phase === 'last'
  const cost = r.options.penalty ? (r.options.level === 'risk' ? 2 : 1) : 0
  const mark = target => act('mark', { target })
  const award = r.mode === 'solo' || (last && r.mode === 'teams')
  function swipe(e) {
    const from = start.current
    start.current = null
    if (!from || busy || last || e.changedTouches.length !== 1) return
    const to = e.changedTouches[0]
    const dy = to.clientY - from.clientY
    if (Math.abs(dy) < 70 || Math.abs(dy) < 1.5 * Math.abs(to.clientX - from.clientX)) return
    if (dy > 0) mark(-1)
    else if (!award) mark(actorIndex(r))
  }
  return <>
    {r.challenge != null && <h3 className="cr-challenge"><Drama/>{challenges[r.challenge]} · +1</h3>}
    {!r.word ? <>
      <h2>Что покажешь?</h2>
      {r.choices.map((word, i) => <button key={i} className={'cr-ticket rank' + i} disabled={busy} onClick={() => act('choose', { index: i })}>
        <span><small>{['Лёгкое', 'Среднее', 'Сложное'][i]}</small>{word}</span><b>+{i+1}</b>
      </button>)}
    </> : <>
      <article key={r.word} className="cr-card"
        onTouchStart={e => { start.current = e.touches.length === 1 ? e.touches[0] : null }}
        onTouchEnd={swipe}>
        <small>{last ? 'Последнее слово' : 'Покажи без слов'}</small>
        <strong>{r.word}</strong>
        <b>✦ &nbsp; +{r.points + Number(r.options.theatre)} &nbsp; ✦</b>
      </article>
      {award && <h3>Кто угадал?</h3>}
      <div className={award ? 'cr-choices' : 'cr-stack'}>
        {targets(r, last).map(i => <button key={i} disabled={busy} className="cr-primary" onClick={() => mark(i)}>
          <Check/>{award ? names[i] : 'Угадали'}</button>)}
        <button className="cr-secondary" disabled={busy} onClick={() => mark(-1)}>
          <FastForward/>{last ? 'Никто' : 'Пропуск' + (cost ? ' −' + cost : '')}</button>
      </div>
    </>}
  </>
}

export default function Match({ room: r, busy, host, act }) {
  const names = r.mode === 'solo' ? r.players.map(p => p.name) : r.mode === 'coop' ? ['Общий счёт'] : r.names
  const speaker = r.players.find(p => p.id === r.queue[r.turn])
  const end = r.phase === 'end'
  const leader = Math.max(...r.scores)
  const canEdit = host || r.control
  return <div className="cr-stack">
    {r.phase === 'ready' && <>
      <div className="cr-ready">
        <Poster compact/>
        <small>{r.teams > 1 ? r.names[speaker.team] : 'На сцене'}</small>
        <h2>{speaker.name}</h2>
        <p>{r.options.seconds} сек · {r.options.level === 'risk' ? 'Риск' : 'Классика'}</p>
      </div>
      {r.control ? <button className="cr-primary" disabled={busy} onClick={() => act('begin')}>Начать ход</button> : <small>Ждём начала хода</small>}
    </>}
    {['play', 'last'].includes(r.phase) && <>
      <div className="cr-row"><h3>{speaker.name}</h3><b>{r.scores[actorIndex(r)]} очк.</b></div>
      {r.phase === 'last' ? <h2>Угадывают все!</h2> : <Clock deadline={r.deadline} seconds={r.options.seconds}/>}
      {r.control ? <Turn {...{ r, busy, names, act }}/> : <div className="cr-ready"><Poster compact/><h2>Показывает {speaker.name}</h2></div>}
    </>}
    {r.take && !r.result && <button className="cr-secondary" disabled={busy} onClick={() => act('take')}>Перенести ход на мой телефон</button>}
    {r.result && <div className="cr-finish">
      {end && <Trophy size={50}/>}
      <small>{end ? 'Финал' : 'Ход завершён'}</small>
      <h2>{end ? (r.mode === 'coop' ? leader + ' очк.' : r.scores.map((v, i) => v === leader && names[i]).filter(Boolean).join(' и ')) : speaker.name}</h2>
    </div>}
    {(r.result || r.phase === 'ready' || !r.control) && <section>
      {r.scores.map((score, i) => <div className="cr-row" key={i}><span>{names[i]}</span><b>{score}</b></div>)}
    </section>}
    {r.result && <>
      {end && host && <>
        <button className="cr-primary" disabled={busy} onClick={() => act('rematch')}>Реванш</button>
        <button className="cr-secondary" disabled={busy} onClick={() => act('reset')}>В лобби</button>
      </>}
      {!end && canEdit && <button className="cr-primary" disabled={busy} onClick={() => act('next')}>Следующий ход</button>}
      {!!r.result.cards.length && <section>
        {r.result.cards.map((c, i) => <div key={i} className="cr-row cr-result"><span>{c.word}</span>
          <Dropdown triggerClass="cr-select" ariaLabel={'Результат — ' + c.word} disabled={!canEdit || busy} value={c.target}
            onChange={v => act('revise', { index: i, target: v })}
            options={[
              { value: -1, label: (c.last ? 'Никто' : 'Пропуск') + (c.cost ? ' −' + c.cost : '') },
              ...targets(r, c.last).map(value => ({ value, label: '+' + c.points + ' · ' + (r.mode === 'coop' ? 'Верно' : names[value]) })),
            ]} /></div>)}
      </section>}
    </>}
  </div>
}
