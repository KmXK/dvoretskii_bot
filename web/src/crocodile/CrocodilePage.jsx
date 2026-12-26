import { useEffect, useState } from 'react'
import { ArrowRight, BookOpen, ChevronLeft, KeyRound, Smartphone, UsersRound, X } from 'lucide-react'
import * as Dialog from '@radix-ui/react-dialog'
import { normalizeCode } from '../party/links'
import Poster from './Poster'
import Lobby from './Lobby'
import Match from './Match'
import { useGame } from './useGame'
import '@fontsource-variable/nunito'
import './game.css'

function Home({ act, busy, offline, preview }) {
  const [code, setCode] = useState(() => normalizeCode(new URLSearchParams(location.search).get('code')))
  const [join, setJoin] = useState(!!code)
  return <>
    <Poster />
    <div className="cr-menu">
      <button className="cr-primary" disabled={busy} onClick={() => act('phone')}><Smartphone/>Один телефон<ArrowRight/></button>
      <button className="cr-secondary" disabled={busy || offline || preview} onClick={() => act('create')}><UsersRound/>Создать комнату<ArrowRight/></button>
      {join ? <form className="cr-row" onSubmit={e => { e.preventDefault(); act('join', { code }) }}>
        <input aria-label="Код комнаты" placeholder="Код комнаты" autoFocus value={code} onChange={e => setCode(normalizeCode(e.target.value))}/>
        <button className="cr-primary" disabled={busy || offline || preview || code.length !== 6}>Войти</button>
      </form> : <button className="cr-text" disabled={preview || offline} onClick={() => setJoin(true)}><KeyRound size={18}/>Войти по коду</button>}
      {preview && <small>Предпросмотр · Доступна игра на одном телефоне</small>}
    </div>
  </>
}

function Rules() {
  return <div className="cr-stack">
    <p>Показывайте жестами и мимикой. Звуки, буквы и указания на предметы вокруг запрещены.</p>
    <p><b>Классика.</b> За угаданное слово +1, за пропуск −1. В «Риске» выбирайте задание на 1, 2 или 3 очка. Пропуск стоит 2 очка. Время на выбор входит в ход. Свайп вниз по карточке — пропуск, вверх в командах и кооперативе — верный ответ.</p>
    <p><b>Один против всех.</b> Очки получают оба — кто показал и кто угадал. За пропуск отвечает показывающий.</p>
    <p><b>Последнее слово.</b> Когда время выйдет, отвечать могут все. Если никто не угадал, штрафа нет.</p>
    <p><b>Финиш.</b> При игре на очки завершаем круг, чтобы у всех было поровну ходов. При равенстве лидеров играем ещё круг. В кооперативе у всех общий счёт и по одному ходу.</p>
  </div>
}

export default function CrocodilePage({ preview = false }) {
  const game = useGame(preview)
  const { room, act, host, offline, busy } = game
  const [dialog, open] = useState('')
  const close = () => open('')
  const lobby = room?.phase === 'lobby'
  useEffect(() => { window.scrollTo(0, 0) }, [room?.phase])
  return <div className={'cr' + (!room ? ' cr-home' : '')}>
    <header className="cr-row">
      {room ? <button onClick={() => open('Выйти из игры?')}><ChevronLeft size={18}/>Крокодил</button> : <span>✦ &nbsp; 2–20 игроков</span>}
      <button onClick={() => open('Как играть')}><BookOpen size={16}/>Правила</button>
    </header>
    {offline && <div role="alert">Нет связи с сервером. Восстанавливаем…</div>}
    {room?.claim && <button className="cr-secondary" onClick={() => act('claim')}>Стать ведущим</button>}
    {!room ? <Home {...game}/> : lobby ? <Lobby {...game}/> : <Match {...game}/>}
    <Dialog.Root open={!!dialog} onOpenChange={v => !v && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="cr-overlay"/>
        <Dialog.Content className="cr cr-dialog cr-stack" aria-describedby={undefined}>
          <div className="cr-row"><Dialog.Title>{dialog}</Dialog.Title><Dialog.Close aria-label="Закрыть"><X/></Dialog.Close></div>
          {dialog === 'Как играть' ? <Rules/> : <>
            <p>{room?.local ? 'Партия на этом телефоне завершится.' : 'Во время игры вернуться в комнату по коду нельзя.'}</p>
            {host && !lobby && <button className="cr-secondary" disabled={busy} onClick={async () => { if (await act('reset')) close() }}>Вернуться в лобби</button>}
            <button className="cr-primary" disabled={busy} onClick={async () => { if (await act('leave')) close() }}>Выйти</button>
          </>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </div>
}
