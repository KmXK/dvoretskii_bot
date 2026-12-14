import { useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { ArrowRight, Crown, LockKeyhole, Smartphone, X } from 'lucide-react'
import { SecretCard } from './Cards'

function PinForm({ busy, label, submit }) {
  const [pin, setPin] = useState('')
  async function send(e) {
    e.preventDefault()
    if (busy || pin.length !== 4) return
    if (!await submit(pin)) setPin('')
  }
  return (
    <form className="space-y-4 mt-4" onSubmit={send}>
      <input className="mf-input mf-code" aria-label="PIN ведущего" type="password" autoComplete="new-password"
        inputMode="numeric" placeholder="4 цифры" value={pin} maxLength={4} disabled={busy}
        onChange={e => setPin(e.target.value.replace(/\D/g, ''))} />
      <button className="mf-btn mf-primary w-full" disabled={busy || pin.length !== 4}>
        <LockKeyhole size={17} />{label}
      </button>
    </form>
  )
}

export function ProtectedAction({ children, act, busy, player, disabled }) {
  const label = player ? 'Показать карту' : 'Раздать карты'
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild>{children}</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/80 backdrop-blur-md" />
        <Dialog.Content className="mafia mf-dialog">
          <Dialog.Close className="mf-icon absolute top-3 right-3" aria-label="Отмена"><X size={20} /></Dialog.Close>
          <Dialog.Title className="text-xl font-bold">Придумайте PIN ведущего</Dialog.Title>
          <Dialog.Description className="mf-muted mt-2">
            {player && <b className="block mb-1">№ {player.seat} · {player.name}</b>}
            Он понадобится, чтобы вернуться ко всем картам.
          </Dialog.Description>
          <PinForm busy={busy || disabled} label={label}
            submit={pin => player ? act('show', { seat: player.seat, pin }) : act('deal', { pin })} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

export function Handoff({ room, act, busy, offline }) {
  const { current, index, total } = room.passing
  const [finished, setFinished] = useState(false)
  return (
    <Dialog.Root open>
      <Dialog.Portal>
        <Dialog.Content className="mafia mf-pass" aria-describedby={undefined}
          onEscapeKeyDown={e => e.preventDefault()} onInteractOutside={e => e.preventDefault()}>
          <div className="mx-auto max-w-sm text-center">
            {offline && <div role="alert" className="mb-3 text-red-400">Нет связи. Переподключаемся…</div>}
            {current ? <>
              <div className="mf-line mf-gold justify-center text-sm mb-3">
                <Smartphone />Передайте телефон{total > 1 && ` · ${index + 1} из ${total}`}
              </div>
              <Dialog.Title className="text-2xl font-bold">{current.name}</Dialog.Title>
              <SecretCard room={current} finished={finished} onFinish={() => setFinished(true)} />
              {finished && <button className="mf-btn mf-primary w-full" disabled={busy} onClick={() => act('next')}>
                {index + 1 < total ? 'Следующий игрок' : 'Вернуть ведущему'}<ArrowRight size={17} />
              </button>}
            </> : <>
              <Crown size={38} className="mf-gold mx-auto mb-4" />
              <Dialog.Title className="text-2xl font-bold">Телефон ведущему</Dialog.Title>
              <PinForm busy={busy} label="Открыть все карты" submit={pin => act('unlock', { pin })} />
              <button className="mf-muted mt-8" disabled={busy} onClick={() => {
                if (window.confirm('Завершить партию без PIN? Карты и заметки исчезнут у всех. Участники останутся в комнате.')) act('finish')
              }}>Забыли PIN? Завершить партию</button>
            </>}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
