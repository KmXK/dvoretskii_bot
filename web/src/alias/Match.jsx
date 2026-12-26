import { useEffect, useState } from 'react'
import { AnimatePresence } from 'framer-motion'
import { ArrowDown, ArrowRight, ArrowUp, Check, EyeOff, Play, RotateCcw, Trophy, Users, X } from 'lucide-react'
import { Bubbles } from './Art'
import WordCard from './WordCard'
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

function standings(room) {
  if (room.teams !== 1) return roomTeams(room)
  return room.players.map(p => ({ title: p.name, Icon: Users }))
}

function TurnScores({ teams, scores, delta, personal }) {
  return <table className="al-totals" aria-label={personal ? "Личный счёт" : "Счёт команд"} aria-live="polite">
    <thead><tr><th>{personal ? 'Игрок' : 'Команда'}</th><th>За ход</th><th>Всего</th></tr></thead>
    <tbody>{teams.map((team, i) => <tr key={i} data-team={i % 4}>
      <th scope="row"><b><team.Icon size={18} />{team.title}</b></th>
      <td className={delta[i] > 0 ? 'al-gain' : delta[i] < 0 ? 'al-loss' : ''}>
        {delta[i] > 0 ? '+' : ''}{delta[i]}
      </td>
      <td><strong>{scores[i]}</strong></td>
    </tr>)}</tbody>
  </table>
}

function TurnWords({ result, teams, editable, busy, act, personal }) {
  const penalty = personal ? '0' : '−1'
  return <div className="al-panel al-review">
    <div className="al-row">
      <h2>Слова хода</h2>
      <small>Угадано {result.hits} · Пропущено {result.skips}</small>
    </div>
    {!!result.cards.length && <ol>{result.cards.map(({ word, hit }, index) => <li className="al-row" key={index}>
      <b>{word}</b>
      {editable ? <div className="al-marks">
        {[false, true].map(value => <button key={String(value)} className={value ? 'al-gain' : 'al-loss'}
          disabled={busy} aria-pressed={hit === value} aria-label={(value ? 'Угадали' : 'Пропуск') + ' · ' + word}
          onClick={() => hit !== value && act('correct', { index, hit: value })}>
          {value ? <Check /> : <X />}{value ? '+1' : penalty}
        </button>)}
      </div> : <b className={hit ? 'al-gain' : 'al-loss'}>{hit ? '+1' : penalty}</b>}
    </li>)}</ol>}
    <div className="al-result">
      <small>Последнее слово</small>
      <h2>{result.word}</h2>
      {editable ? <select aria-label="Кто угадал последнее слово" value={result.team} disabled={busy}
        onChange={event => act('correct_last', { team: Number(event.target.value) })}>
        {teams.map(({ title }, i) => <option key={i} value={i}>{title} +1</option>)}
        <option value={-1}>Никто не угадал</option>
      </select> : <b>{result.team === -1 ? 'Никто не угадал' : teams[result.team].title + ' +1'}</b>}
    </div>
  </div>
}

function Summary({ room, act, host, busy }) {
  const { result, scores } = room
  const teams = standings(room)
  const personal = room.teams === 1
  const speaker = room.players.find(p => p.id === room.queue[room.turn])
  const winners = teams.filter((_, i) => scores[i] === Math.max(...scores))
  const end = room.phase === 'end'
  const next = room.players.find(p => p.id === room.queue[(room.turn + 1) % room.queue.length])
  const editable = host || room.control
  return <>
    <div className="al-panel al-standing">
      <h1>{end && <Trophy className="text-gold" size={32} />}
        {!end ? 'Итоги хода' : winners.length === 1 && personal ? 'Победа · ' + winners[0].title : winners.length === 1 ? 'Победили «' + winners[0].title + '»!' : 'Ничья!'}</h1>
      <TurnScores personal={personal} teams={teams} scores={scores} delta={result.delta} />
    </div>
    <TurnWords personal={personal} result={result} teams={personal ? [{ title: speaker.name }] : teams} editable={editable} busy={busy} act={act} />
    {end ? host ? <>
      <button className="al-main" disabled={busy} onClick={() => act('rematch')}><RotateCcw />Реванш</button>
      <button className="al-alt" disabled={busy} onClick={() => act('reset')}>В лобби</button>
    </> : <p>Ждём решения ведущего</p>
      : editable ? <button className="al-main" disabled={busy} onClick={() => act('next')}>
        Дальше · {next.name} <ArrowRight /></button> : <p>Дальше объясняет {next.name}</p>}
  </>
}

export default function Match(props) {
  const { room, act, busy, allPacks } = props
  const { phase, scores, queue, turn, control, result } = room
  const speaker = room.players.find(p => p.id === queue[turn])
  const teams = standings(room)
  const index = room.teams === 1 ? room.players.indexOf(speaker) : speaker.team
  const team = teams[index]
  const device = room.players.find(p => p.id === speaker.device)
  const last = phase === 'last'
  const together = room.teams === 1
  const me = !room.local && room.players.find(p => p.id === room.me)
  const guessers = room.players.filter(p => p !== speaker && (last || p.team === speaker.team))
  const role = me === speaker ? 'Вы объясняете' : guessers.includes(me) ? 'Вы угадываете' : 'Вы наблюдаете'
  const playing = phase === 'play'
  useEffect(() => {
    if (last) navigator.vibrate?.([180, 90, 180])
  }, [last])
  return <section className="al-match al-stack">
    {!result && <div className="al-score">
      {scores.map((score, i) => {
        const { Icon, title } = teams[i]
        return <div key={i} data-team={i % 4} className={index === i ? 'active' : ''}>
          <b><Icon size={16} />{title}</b><strong>{score}</strong>
        </div>
      })}
    </div>}
    <div className="al-row"><b>Объясняет {speaker.name}</b><small>{room.goal ? goalTitle(room.goal) : `Ход ${turn + 1} из ${queue.length}`}</small></div>
    {!result && <div className="al-panel" style={{ overflowWrap: 'anywhere' }}>
      {me && <strong>{role} · {together ? me.name : teams[me.team].title}</strong>}
      <p>{last || together ? 'Угадывают все остальные' : 'Угадывает команда «' + team.title + '»'}</p>
      <b>{guessers.map(p => p.name).join(', ')}</b>
    </div>}
    {phase === 'ready'  && <div className="al-center al-panel">
      <Bubbles />
      <small>Партия {room.game} · 60 секунд</small>
      <h1>{control ? 'Ваш ход, ' + speaker.name : 'Ждём начала хода'}</h1>
      {control ? <button className="al-main" disabled={busy} onClick={() => act('begin')}>
        <Play />Начать минуту
      </button> : device?.id !== speaker.id && <p>На телефоне · {device?.name}</p>}
    </div>}
    {(playing || last) && <>
      {playing ? <Clock deadline={room.deadline} /> : <div className="al-last">
        <Users size={24} /><div><h2>Последнее слово!</h2></div>
      </div>}
      {control ? <>
        <div className="al-deck">
          <AnimatePresence custom={room.hits}>
            <WordCard key={room.hits + room.skips} room={room} pack={allPacks[room.source]} act={act} busy={busy} />
          </AnimatePresence>
        </div>
        {last ? <>
          <h2>{together ? 'Угадали?' : 'Кто угадал первым?'}</h2>
          <div className="al-buttons">
            {(together ? [team] : teams).map(({ title }, i) => <button key={i} className="al-alt" data-team={i % 4}
              disabled={busy} onClick={() => act('award', { team: i })}>{title} +1</button>)}
          </div>
          <button className="al-alt" disabled={busy} onClick={() => act('award', { team: -1 })}>Никто</button>
        </> : <div className="al-buttons">
          <button className="al-alt" disabled={busy} onClick={() => act('skip')}><ArrowDown />{together ? 'Пропуск' : 'Пропуск −1'}</button>
          <button className="al-main" disabled={busy} onClick={() => act('hit')}><ArrowUp />Угадали +1</button>
        </div>}
      </> : <div className="al-center al-panel">
        <EyeOff size={40} />

        <p>Угадано за ход · {room.hits}</p>
      </div>}
    </>}
    {room.take && !result && <button className="al-alt" disabled={busy} onClick={() => act('take')}>
      Нет связи · Перенести ход на мой телефон
    </button>}
    {result && <Summary {...props} />}
  </section>
}
