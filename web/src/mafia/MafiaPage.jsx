import { useRoomInvite } from '../party/useRoomInvite'
import { useEffect, useRef, useState } from 'react'
import { BookOpen, Check, Crown, Layers, LogOut, NotebookPen, RotateCcw, Save, Smartphone, X } from 'lucide-react'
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
  const messages = {
    finish: 'Завершить партию? Карты и заметки исчезнут. Участники и настройки колоды останутся.',
    close: room.local ? 'Закрыть комнату? Список игроков и настройки исчезнут.'
      : 'Закрыть комнату для всех? В следующий раз придётся войти заново.',
    leave: room.dealt ? 'Выйти из партии? Вернуться к карте будет нельзя.' : 'Выйти из комнаты?',
  }
  function confirmAction(action) {
    if (window.confirm(messages[action])) act(action)
  }
  return (
    <div className="flex flex-col items-center gap-5 mt-5 text-sm">
      {room.host && room.dealt && (
        <button className="mf-btn mf-primary w-full max-w-sm" disabled={busy} onClick={() => confirmAction('finish')}>
          <RotateCcw size={17} />Завершить партию
        </button>
      )}
      <div className="flex flex-wrap justify-center gap-5">
        {!room.local && (!room.host || !room.dealt) && (
          <button className="mf-line mf-muted" disabled={busy} onClick={() => confirmAction('leave')}>
            <LogOut />Выйти
          </button>
        )}
        {room.host && (
          <button className="flex items-center gap-2 text-red-400" disabled={busy} onClick={() => confirmAction('close')}>
            <X size={16} />Закрыть комнату
          </button>
        )}
      </div>
    </div>
  )
}

export default function MafiaPage() {
  const props = useRoom()
  useRoomInvite(props, !!props.rules)
  const { room, rules, offline } = props
  const [tab, setTab] = useState('room')
  const header = useRef(null)
  const round = room?.round
  const dealt = room?.dealt
  useEffect(() => {
    if (round > 1 && !dealt) header.current?.scrollIntoView({ block: 'start' })
  }, [round, dealt])
  const section = dealt ? (room.host ? 'Ведущий' : 'Моя карта') : 'Комната'
  return (
    <div className="mafia mf-page">
      {room ? <header ref={header} className="mf-compact scroll-mt-16">
        <h1>Мафия</h1>
        <span className="ml-auto rounded-full bg-black/70 px-3 py-1 text-amber-100 font-semibold">Партия № {round}</span>
      </header> : <Poster />}
      {offline && !room?.passing && <div role="alert" className="mt-4 text-center text-red-400">Нет связи. Переподключаемся…</div>}
      {!rules ? <Loader scale={0.55} /> : <>
        {!room?.passing && <nav className="mf-tabs">
          <button aria-pressed={tab === 'room'} onClick={() => setTab('room')}><Layers size={17} />{section}</button>
          <button aria-pressed={tab === 'rules'} onClick={() => setTab('rules')}><BookOpen size={17} />Варианты правил</button>
        </nav>}
        <Motion.div key={[room?.code, round, dealt].join(':')} initial={{ opacity: 0, y: 7 }} animate={{ opacity: 1, y: 0 }}>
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
