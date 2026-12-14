import { AnimatePresence, motion as Motion } from 'framer-motion'
import * as Dialog from '@radix-ui/react-dialog'
import { Check, Crown, Dices, Minus, Plus, Radio, Users, X } from 'lucide-react'
import Poster from './Poster'
import agent from './agent.svg'
import local from './local.svg'

export function Hero() {
  return (
    <div className="spy-hero">
      <Poster />
      <div>
        <small><Radio size={15} /> 3–12 игроков</small>
        <h1>Шпион</h1>
        <p>Вычисли чужого.<br />Или сыграй своего.</p>
      </div>
    </div>
  )
}

export function Sheet({ trigger, title, children }) {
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

function RevealedRoles({ room }) {
  return <section className="spy-panel">
    <h2><Users /> Роли игроков</h2>
    <div className="spy-revealed">
      {room.roster.map((p, index) =>
        <Motion.div key={p.seat} className="spy-result"
          initial={{ rotateY: -90, opacity: 0 }} animate={{ rotateY: 0, opacity: 1 }}
          transition={{ delay: .12 + index * .09, duration: .4 }}>
          <img src={p.spy ? agent : local} alt="" />
          <span className="spy-result-number">№{p.seat}</span>
          {p.active && <Crown size={18} aria-label="Победа" />}
          <b>{p.name}</b>
          <small className={p.spy ? 'spy-agent-text' : 'spy-local-text'}>{p.spy ? 'Шпион' : 'Мирный'}</small>
        </Motion.div>)}
    </div>
  </section>
}

export function People({ room, act, busy }) {
  if (room.phase === 'end') return <RevealedRoles room={room} />
  return <section className="spy-panel">
    <h2><Users /> Игроки <span className="spy-tag">{room.roster.length}/12</span></h2>
    <div className="spy-people">
      <AnimatePresence initial={false}>
        {room.roster.map(p => <Motion.div key={p.seat} layout="position" className="spy-person"
          initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}>
          <span className={'spy-badge' + (p.online && !p.left ? ' live' : '')}>{String(p.seat).padStart(2, '0')}</span>
          <span className="truncate">{p.name}{room.me === p.seat && <small> · вы</small>}</span>
          {p.guest && <small>{room.seats.includes(p.seat) ? 'ваш гость' : 'гость'}</small>}
          {room.host === p.seat && <Crown size={15} className="text-gold" aria-label="Ведущий" />}
          <span className="ml-auto" />
          {p.left ? <small>Вышел</small>
            : p.dismissible ? <Sheet trigger="Убрать" title={'Убрать игрока ' + p.name + '?'}>
              <p>Вместе с игроком выйдут его гости. Во время партии вернуться нельзя.</p>
              <Dialog.Close asChild><button className="spy-main" disabled={busy}
                onClick={() => act('dismiss', { target: p.seat })}>Убрать из комнаты</button></Dialog.Close>
            </Sheet>
            : !room.local && !p.online ? <small>Нет связи</small>
            : room.phase !== 'lobby' && !p.active ? <small>Вне игры</small>
            : p.ready && <Check size={17} className="text-spotify-green" aria-label="Готово" />}
        </Motion.div>)}
      </AnimatePresence>
    </div>
  </section>
}

export function Settings({ value, change, busy, limit = 12 }) {
  const { count } = value
  const fixed = count !== 0
  return <>
    <div className="spy-row">
      <b>Шпионы</b>
      <button className="spy-chip" aria-pressed={!fixed} disabled={busy}
        onClick={() => change({ count: fixed ? 0 : 1 })}>
        <Dices size={16} /> Случайно {!fixed && <Check size={14} />}
      </button>
      <div className="spy-step">
        <button aria-label="На одного меньше" disabled={busy || count <= 1} onClick={() => change({ count: count - 1 })}><Minus size={16} /></button>
        <strong>{count || '?'}</strong>
        <button aria-label="На одного больше" disabled={busy || count >= limit} onClick={() => change({ count: count + 1 })}><Plus size={16} /></button>
      </div>
    </div>
    <p className="spy-hint">{fixed
      ? 'Все увидят число шпионов. Можно выбрать хоть весь стол.'
      : 'От одного до всех. Точное число узнаете только в финале.'}</p>
  </>
}
