import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { ChevronLeft, ChevronRight, Eye, EyeOff, X } from 'lucide-react'
import deck from './deck.webp'
import second from './second.webp'
import third from './third.webp'

const sheets = [deck, second, third]

export function Portrait({ art, image, variant = art == null ? 1 : 0, className = '' }) {
  if (image) return <img alt="" className={'mf-art object-cover ' + className} src={image} />
  const index = art ?? 8
  const style = {
    backgroundImage: 'url(' + sheets[variant] + ')',
    backgroundPosition: (index % 3 * 50) + '% ' + (Math.floor(index / 3) * 50) + '%',
  }
  return <span aria-hidden="true" className={'mf-art ' + className} style={style} />
}

export function Poster() {
  useEffect(() => {
    // Keep every portrait sheet available if the table goes offline.
    for (const url of sheets) new Image().src = url
  }, [])
  return (
    <header className="mf-poster">
      <div className="mf-title">
        <div className="mf-ornament">◆</div>
        <h1>Мафия</h1>
        <p>Тайная раздача ролей</p>
      </div>
      <div className="mf-fan" aria-hidden="true">
        {[1, 2, 0].map(art => <Portrait key={art} art={art} />)}
      </div>
    </header>
  )
}

export function RoleInfo({ card, children, className }) {
  const [variant, setVariant] = useState(0)
  return (
    <Dialog.Root>
      <Dialog.Trigger className={className}>{children}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/80 backdrop-blur-md" />
        <Dialog.Content className="mafia mf-dialog">
          <Dialog.Close aria-label="Закрыть" className="mf-icon absolute top-3 right-3"><X size={20} /></Dialog.Close>
          <div className="flex items-center justify-center gap-3">
            <button type="button" className="mf-icon" aria-label="Предыдущий портрет" onClick={() => setVariant((variant + 2) % 3)}><ChevronLeft /></button>
            <Portrait key={variant} art={card.art} variant={variant} className="mf-large" />
            <button type="button" className="mf-icon" aria-label="Следующий портрет" onClick={() => setVariant((variant + 1) % 3)}><ChevronRight /></button>
          </div>
          <p aria-live="polite" className="mf-label mt-4">Портрет {variant + 1} из 3</p>
          <Dialog.Title className="text-2xl font-bold mt-1">{card.name}</Dialog.Title>
          <Dialog.Description className="mf-muted mt-2">{card.text}</Dialog.Description>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

export function SecretCard({ room, finished = false, onFinish }) {
  const [open, setOpen] = useState(false)
  const { card } = room
  function flip() {
    if (open) onFinish?.()
    setOpen(!open)
  }
  useEffect(() => {
    const hide = () => setOpen(false)
    window.addEventListener('blur', hide)
    document.addEventListener('visibilitychange', hide)
    return () => {
      window.removeEventListener('blur', hide)
      document.removeEventListener('visibilitychange', hide)
    }
  }, [])
  return (
    <div className="mf-secret">
      <p className="mf-label">Игрок № {room.seat}{!onFinish && ' · ' + room.name}</p>
      <button type="button" aria-pressed={open} className="mf-reveal" disabled={finished} onClick={flip}>
        <span className={'mf-flip' + (open ? ' is-open' : '')}>
          <Portrait art={8} className="mf-back" />
          <span className="mf-face" aria-hidden={!open}>
            <Portrait {...card} />
            <strong>{card.name}</strong>
          </span>
        </span>
        {!finished && <span className="mf-hint">{open ? <EyeOff size={18} /> : <Eye size={18} />}{open ? 'Скрыть карту' : 'Открыть карту'}</span>}
      </button>
    </div>
  )
}
