import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion as Motion, MotionConfig } from 'framer-motion'
import * as Dialog from '@radix-ui/react-dialog'
import {
  BookOpen, Check, Crown, Fingerprint, LogOut, MessagesSquare, Send, Users, X,
} from 'lucide-react'
import Loader from '../components/Loader'
import { Lobby, Waiting } from './Lobby'
import { Match, Rules } from './Match'
import { useSpy } from './useSpy'
import './spy.css'

function Sheet({ trigger, title, children }) {
  return <Dialog.Root>
    <Dialog.Trigger className="spy-link">{trigger}</Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
      <Dialog.Content className="spy spy-dialog" aria-describedby={undefined}>
        <div className="spy-row">
          <Dialog.Title>{title}</Dialog.Title>
          <Dialog.Close className="spy-link" aria-label="Закрыть"><X size={20} /></Dialog.Close>
        </div>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}

function People({ room }) {
  return <section className="spy-panel">
    <h2><Users /> Игроки <span className="spy-tag">{room.roster.length}/12</span></h2>
    <div className="spy-people">
      <AnimatePresence initial={false}>
        {room.roster.map((p, index) => <Motion.div key={p.seat} layout="position" className="spy-person"
          initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}>
          <span className={'spy-badge' + (p.online && !p.left ? ' live' : '')}>{String(p.seat).padStart(2, '0')}</span>
          <span className="truncate">{p.name}{room.me === p.seat && <small> · вы</small>}</span>
          {room.host === p.seat && <Crown size={15} className="text-gold" aria-label="Ведущий" />}
          <span className="ml-auto" />
          {room.phase === 'end' ? <Motion.b className={p.spy ? 'text-rose-400' : ''}
            initial={{ opacity: 0, x: 8 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: .12 + index * .07 }}>
            {p.spy ? 'Шпион' : 'Мирный'}</Motion.b>
            : p.left ? <small>Вышел</small>
            : !p.online ? <small>Нет связи</small>
            : room.phase !== 'lobby' && !p.active ? <small>Вне игры</small>
            : p.ready && <Check size={17} className="text-spotify-green" aria-label="Готово" />}
        </Motion.div>)}
      </AnimatePresence>
    </div>
    {room.phase === 'lobby' && <p className="spy-hint">При потере связи место сохраняется на 90 секунд.</p>}
  </section>
}

function Chat({ room, act, busy, me }) {
  const [text, setText] = useState('')
  const log = useRef(null)
  const latest = room.messages.at(-1)
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [latest?.seat, latest?.text, room.messages.length])
  async function send(e) {
    e.preventDefault()
    if (await act('chat', { text })) setText('')
  }
  return <section className="spy-panel">
    <h2><MessagesSquare /> Чат комнаты</h2>
    <div ref={log} className="spy-log" role="log">
      {!latest && <p className="spy-hint">Можно общаться здесь или вслух.</p>}
      {room.messages.map((m, i) => <p key={i}>
        <b className={m.seat === room.me ? 'spy-accent' : ''}>№{m.seat} {m.name}</b> {m.text}
      </p>)}
    </div>
    {(me.active || room.phase === 'lobby') && <form className="spy-row" onSubmit={send}>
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
        <p>Во время партии вернуться за этот стол уже не получится.</p>
        <Dialog.Close asChild><button className="spy-main" disabled={busy} onClick={() => act('leave')}>Выйти из комнаты</button></Dialog.Close>
      </Sheet>
    </div>
    <div className="spy-columns">
      <div className="spy-stack">
        {room.phase === 'lobby' ? <Waiting {...props} /> : <Match {...props} me={me} />}
        {['lobby', 'talk', 'vote'].includes(room.phase) && <Chat {...props} room={room} me={me} />}
      </div>
      <People room={room} />
    </div>
  </>
}

export default function SpyPage() {
  const props = useSpy()
  const { data, offline } = props
  const code = data?.room?.code
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [code, data?.room?.stage])
  return <MotionConfig reducedMotion="user">
    <div className="spy spy-stack">
      <div className="spy-row">
        <small className="spy-label"><Fingerprint size={18} /> Игры / Шпион</small>
        <Sheet trigger={<><BookOpen size={16} /> Как играть</>} title="Правила игры"><Rules /></Sheet>
      </div>
      {offline && <div role="alert" className="text-rose-400">Нет связи. Восстанавливаем соединение…</div>}
      {!data ? <Loader className="min-h-72" label="Ищем комнаты…" /> :
        <Motion.div className="spy-stack" key={code || 'lobby'}
          initial={{ opacity: 0, y: 10 }} animate={{ opacity: 1, y: 0 }}>
          {code ? <Room {...props} /> : <Lobby {...props} />}
        </Motion.div>}
    </div>
  </MotionConfig>
}
