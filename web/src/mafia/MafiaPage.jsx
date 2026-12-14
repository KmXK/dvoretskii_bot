import { useState } from 'react'
import { BookOpen, Check, Crown, Layers, LogOut, NotebookPen, Save, Smartphone, X } from 'lucide-react'
import { motion as Motion } from 'framer-motion'
import Loader from '../components/Loader'
import { useRoom } from './useRoom'
import { Portrait, Poster, SecretCard } from './Cards'
import Lobby, { Start } from './Lobby'
import Rules from './Rules'
import { Handoff, ProtectedAction } from './Handoff'
import './mafia.css'

function Host({ room, act, busy, offline }) {
  const [draft, setDraft] = useState(null)
  if (room.passing) return <Handoff key={room.passing.index} {...{ room, act, busy, offline }} />
  const dirty = draft != null && draft !== room.notes
  async function save() {
    if (await act('notes', { notes: draft })) setDraft(null)
  }
  return (
    <div className="mf-columns">
      <section className="mf-box">
        <h2 className="mf-line mb-3"><Crown />Все карты · {room.players.length}</h2>
        {room.players.map(player => (
          <div className="mf-row" key={player.seat}>
            <span className="mf-muted w-5">{player.seat}</span>
            <Portrait {...player.card} />
            <span className="flex-1">
              <b>{player.name}</b>{player.guest && !room.local && <small className="ml-2">Гость</small>}
              <span className="block mf-gold">{player.card.name}</span>
            </span>
            <ProtectedAction {...{ act, busy, player }}>
              <button className="mf-icon" aria-label={'Показать карту · ' + player.name} disabled={busy}>
                <Smartphone size={18} />
              </button>
            </ProtectedAction>
          </div>
        ))}
      </section>
      <section className="mf-box">
        <h2 className="mf-line mb-3"><NotebookPen />Заметки ведущего</h2>
        <textarea className="mf-input" aria-label="Заметки ведущего" rows={7} maxLength={4000}
          value={draft ?? room.notes} onChange={e => setDraft(e.target.value)} />
        <button className="mf-btn w-full mt-2" onClick={save} disabled={busy || !dirty}>
          {!dirty && room.notes ? <><Check size={16} />Сохранено</> : <><Save size={16} />Сохранить заметки</>}
        </button>
      </section>
    </div>
  )
}

function RoomActions({ room, busy, act }) {
  function exit(close) {
    const message = close ? 'Закрыть партию для всех? Карты и записи исчезнут.'
      : room.dealt ? 'Выйти из партии? Вернуться к карте будет нельзя.' : 'Выйти из комнаты?'
    if (window.confirm(message)) act(close ? 'close' : 'leave')
  }
  return (
    <div className="flex justify-center gap-5 mt-5 text-sm">
      {!room.local && (!room.host || !room.dealt) && <button className="mf-line mf-muted" disabled={busy} onClick={() => exit(false)}><LogOut />Выйти</button>}
      {room.host && <button className="flex items-center gap-2 text-red-400" disabled={busy} onClick={() => exit(true)}><X size={16} />Закрыть партию</button>}
    </div>
  )
}

export default function MafiaPage() {
  const props = useRoom()
  const { room, rules, offline } = props
  const [tab, setTab] = useState('room')
  const dealt = room?.dealt
  const section = dealt ? (room.host ? 'Ведущий' : 'Моя карта') : 'Комната'
  return (
    <div className="mafia mf-page">
      {room ? <header className="mf-compact"><h1>Мафия</h1></header> : <Poster />}
      {offline && !room?.passing && <div role="alert" className="mt-4 text-center text-red-400">Нет связи. Переподключаемся…</div>}
      {!rules ? <Loader scale={0.55} /> : <>
        {!room?.passing && <nav className="mf-tabs">
          <button aria-pressed={tab === 'room'} onClick={() => setTab('room')}><Layers size={17} />{section}</button>
          <button aria-pressed={tab === 'rules'} onClick={() => setTab('rules')}><BookOpen size={17} />Варианты правил</button>
        </nav>}
        <Motion.div key={room?.code + ':' + dealt} initial={{ opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }}>
          <div hidden={tab !== 'room' && !room?.passing}>
            {!room ? <Start {...props} /> : !dealt ? <Lobby {...props} />
              : room.host ? <Host {...props} /> : tab === 'room' && <SecretCard room={room} />}
            {room && !room.passing && <RoomActions {...props} />}
          </div>
          {!room?.passing && <div hidden={tab !== 'rules'}><Rules rules={rules} /></div>}
        </Motion.div>
      </>}
    </div>
  )
}
