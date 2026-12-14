import { useEffect, useState } from 'react'
import { motion as Motion } from 'framer-motion'
import { ArrowDown, ArrowRight, ArrowUp, EyeOff, Play, RotateCcw, Trophy, Users } from 'lucide-react'
import { Bubbles, Cover } from './Art'
import { goalTitle, roomTeams } from './teams'

function Clock({ deadline }) {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 100)
    return () => clearInterval(id)
  }, [])
  const seconds = Math.max(0, Math.min(60, Math.ceil((deadline - now) / 1000)))
  return <div className={'al-timer' + (seconds <= 10 ? ' al-urgent' : '')}>
    <strong>{seconds === 60 ? '1:00' : '0:' + String(seconds).padStart(2, '0')}</strong>
    <div><div style={{ width: seconds / 60 * 100 + '%' }} /></div>
  </div>
}

function Summary({ room, act, host, busy }) {
  const { result, scores } = room
  const teams = roomTeams(room)
  const winners = teams.filter((_, i) => scores[i] === Math.max(...scores))
  const end = room.phase === 'end'
  const next = room.players.find(p => p.id === room.queue[(room.turn + 1) % room.queue.length])
  return <div className="al-panel al-center">
    {end && <Trophy className="text-gold" size={54} />}
    <h1>{!end ? 'Итоги хода' : winners.length === 1 ? 'Победили «' + winners[0].title + '»!' : 'Ничья!'}</h1>
    <p>Угадано +{result.hits} · Пропущено {result.skips ? '−' + result.skips : 0}</p>
    <div className="al-result">
      <small>Последнее слово</small>
      <h2>{result.word}</h2>
      <b>{result.team === -1 ? 'Никто не угадал' : teams[result.team].title + ' +1'}</b>
    </div>
    {end ? host ? <>
      <button className="al-main" disabled={busy} onClick={() => act('rematch')}><RotateCcw />Реванш</button>
      <button className="al-alt" disabled={busy} onClick={() => act('reset')}>В лобби</button>
    </> : <p>Ждём решения ведущего</p>
      : host || room.control ? <button className="al-main" disabled={busy} onClick={() => act('next')}>
        Дальше · {next.name} <ArrowRight /></button> : <p>Дальше объясняет {next.name}</p>}
  </div>
}

export default function Match(props) {
  const { room, act, busy, allPacks } = props
  const { phase, scores, queue, turn, control, result } = room
  const speaker = room.players.find(p => p.id === queue[turn])
  const teams = roomTeams(room)
  const team = teams[speaker.team]
  const device = room.players.find(p => p.id === speaker.device)
  const last = phase === 'last'
  const playing = phase === 'play'
  useEffect(() => {
    if (last) navigator.vibrate?.([180, 90, 180])
  }, [last])
  return <section className="al-match al-stack">
    <div className="al-score">
      {scores.map((score, i) => {
        const { Icon, title } = teams[i]
        return <div key={i} data-team={i} className={speaker.team === i && !result ? 'active' : ''}>
          <b><Icon size={16} />{title}</b><strong>{score}</strong>
        </div>
      })}
    </div>
    <div className="al-row"><b>{team.title} · {speaker.name}</b><small>{room.goal ? goalTitle(room.goal) : `Ход ${turn + 1} из ${queue.length}`}</small></div>
    {phase === 'ready' && <div className="al-center al-panel">
      <Bubbles />
      <small>Партия {room.game} · 60 секунд</small>
      <h1>{control ? 'Телефон берёт ' : 'Объясняет '}{speaker.name}</h1>
      {control ? <>
        <p>Слово должны видеть только вы.</p>
        <button className="al-main" disabled={busy} onClick={() => act('begin')}><Play />Начать минуту</button>
      </> : <p>На телефоне · {device?.name}</p>}
    </div>}
    {(playing || last) && <>
      {playing ? <Clock deadline={room.deadline} /> : <div className="al-last">
        <Users size={24} /><div><h2>Последнее слово!</h2><p>Теперь угадывают все команды</p></div>
      </div>}
      {control ? <>
        <Motion.div key={room.stage} className="al-word" initial={{ y: -7, rotate: -1 }} animate={{ y: 0, rotate: 0 }}
          transition={{ duration: .14 }}
          drag={playing && !busy ? 'y' : false} dragConstraints={{ top: 0, bottom: 0 }}
          dragElastic={0.55} dragMomentum={false}
          onDragEnd={(_, { offset }) => {
            if (!playing || busy || Math.abs(offset.y) < 52 || Math.abs(offset.x) > Math.abs(offset.y)) return
            act(offset.y < 0 ? 'hit' : 'skip')
          }}>
          <div className="al-row"><b>{allPacks[room.source]?.title}</b><Cover id={room.source} /></div>
          <strong lang="ru" className={room.word.length > 18 ? 'long' : ''}>{room.word}</strong>
          <div className="al-row"><b>Угадано · {room.hits}</b><b>Пропущено · {room.skips}</b></div>
        </Motion.div>
        {last ? <>
          <h2>Кто угадал первым?</h2>
          <div className="al-buttons">
            {scores.map((_, i) => <button key={i} className="al-alt" data-team={i}
              disabled={busy} onClick={() => act('award', { team: i })}>{teams[i].title} +1</button>)}
          </div>
          <button className="al-alt" disabled={busy} onClick={() => act('award', { team: -1 })}>Никто</button>
        </> : <div className="al-buttons">
          <button className="al-alt" disabled={busy} onClick={() => act('skip')}><ArrowDown />Пропуск −1</button>
          <button className="al-main" disabled={busy} onClick={() => act('hit')}><ArrowUp />Угадали +1</button>
        </div>}
      </> : <div className="al-center al-panel">
        <EyeOff size={40} />
        <h2>{last ? 'Отвечайте вслух!' : 'Угадывают «' + team.title + '»'}</h2>
        <p>Угадано за ход · {room.hits}</p>
      </div>}
    </>}
    {room.take && !result && <button className="al-alt" disabled={busy} onClick={() => act('take')}>
      Нет связи · Перенести ход на мой телефон
    </button>}
    {result && <Summary {...props} />}
  </section>
}
