import Dropdown from '../components/Dropdown'
import { useRoomInvite } from '../party/useRoomInvite'
import { useEffect, useRef, useState } from 'react'
import { motion as Motion, MotionConfig } from 'framer-motion'
import * as Dialog from '@radix-ui/react-dialog'
import {
  BookOpen, Fingerprint, Globe2, LogOut, MessagesSquare, Send, Smartphone,
} from 'lucide-react'
import Loader from '../components/Loader'
import { Lobby, Waiting } from './Lobby'
import { Match, Rules } from './Match'
import LocalTable from './LocalTable'
import { Hero, People, Sheet } from './Table'
import { useSpy } from './useSpy'
import './spy.css'

function Chat({ room, act, busy }) {
  const [sender, setSender] = useState(null)
  const writers = room.roster.filter(p => room.seats.includes(p.seat) && (p.active || room.phase === 'lobby'))
  const seat = writers.find(p => p.seat === sender)?.seat ?? writers[0]?.seat
  const [text, setText] = useState('')
  const log = useRef(null)
  const latest = room.messages.at(-1)
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [latest?.seat, latest?.text, room.messages.length])
  async function send(e) {
    e.preventDefault()
    if (await act('chat', { text, seat })) setText('')
  }
  return <section className="spy-panel">
    <h2><MessagesSquare /> Чат комнаты</h2>
    <div ref={log} className="spy-log" role="log">
      {room.messages.map((m, i) => <p key={i}>
        <b className={room.seats.includes(m.seat) ? 'spy-accent' : ''}>№{m.seat} {m.name}</b> {m.text}
      </p>)}
    </div>
    {writers.length > 1 && <label>Отправитель
      <Dropdown triggerClass="spy-select" value={seat} onChange={setSender}
        options={writers.map(p => ({ value: p.seat, label: '№' + p.seat + ' · ' + p.name }))} />
    </label>}
    {seat && <form className="spy-row" onSubmit={send}>
      <input placeholder="Сообщение" aria-label="Сообщение" maxLength={280} value={text}
        onChange={e => setText(e.target.value)} />
      <button className="spy-alt" aria-label="Отправить" disabled={!text.trim() || busy}><Send size={18} /></button>
    </form>}
  </section>
}

function Room(props) {
  const { data, act, busy } = props
  const { room } = data
  const me = room.roster.find(p => p.seat === room.me)
  return <>
    <div className="spy-row">
      <h1 className="text-2xl font-extrabold">Шпион</h1>
      <Sheet trigger={<><LogOut size={15} /> Выйти</>} title="Покинуть комнату?">
        <p>{room.seats.length > 1 && 'Вместе с вами выйдут ваши гости. '}Во время партии вернуться за этот стол уже не получится.</p>
        <Dialog.Close asChild><button className="spy-main" disabled={busy} onClick={() => act('leave')}>Выйти из комнаты</button></Dialog.Close>
      </Sheet>
    </div>
    <div className="spy-columns">
      <div className="spy-stack">
        {room.phase === 'lobby' ? <Waiting {...props} /> : <Match {...props} me={me} />}
        {['lobby', 'talk', 'vote'].includes(room.phase) && <Chat {...props} room={room} />}
      </div>
      <div className="spy-stack">
        {room.claim && <button className="spy-alt" disabled={busy} onClick={() => act('claim')}>Стать ведущим</button>}
        <People room={room} act={act} busy={busy} />
      </div>
    </div>
  </>
}

export default function SpyPage() {
  const [local, setLocal] = useState(false)
  const props = useSpy(!local)
  useRoomInvite({ ...props, room: props.data?.room }, !local && !!props.data)
  const { data, offline } = props
  const code = data?.room?.code
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [code, data?.room?.stage, data?.room?.turn])
  return <MotionConfig reducedMotion="user">
    <div className="spy spy-stack">
      <div className="spy-row">
        <small className="spy-label"><Fingerprint size={18} /> Игры / Шпион</small>
        <Sheet trigger={<><BookOpen size={16} /> Как играть</>} title="Правила игры"><Rules /></Sheet>
      </div>
      {local ? <LocalTable onOnline={() => setLocal(false)} /> : <>
        {!code && <>
          <Hero />
          <div className="spy-segment spy-wide">
            <button aria-pressed="true"><Globe2 size={16} /> Онлайн</button>
            <button disabled={props.busy} onClick={() => setLocal(true)}><Smartphone size={16} /> Один телефон</button>
          </div>
        </>}
        {offline && <div role="alert" className="text-rose-400">Нет связи. Восстанавливаем соединение…</div>}
        {!data ? <Loader className="min-h-36" label="Ищем комнаты…" /> :
          <Motion.div className="spy-stack" key={code || 'lobby'}
            initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
            {code ? <Room {...props} /> : <Lobby {...props} />}
          </Motion.div>}
      </>}
    </div>
  </MotionConfig>
}
