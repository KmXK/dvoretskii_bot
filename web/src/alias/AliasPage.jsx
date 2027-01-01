import { useRoomInvite } from '../party/useRoomInvite'
import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { motion as Motion, MotionConfig } from 'framer-motion'
import { BookOpen, Layers, LogOut, MessagesSquare, X } from 'lucide-react'
import Loader from '../components/Loader'
import { useAlias } from './useAlias'
import { Home, Lobby } from './Lobby'
import { Library } from './Packs'
import Match from './Match'
import './alias.css'

function Rules() {
  return <ol className="al-rules">
    <li><b>Играйте вместе или соберите 2–4 команды</b>Вместе можно играть вдвоём. В каждой команде нужно минимум двое. Создайте комнату и раздайте код или играйте на одном телефоне. К любому устройству можно добавить гостей.</li>
    <li><b>Выберите категории</b>Каждый может предложить свой пак из личной коллекции. Слова из выбранных паков перемешиваются.</li>
    <li><b>Объясняйте по очереди</b>У вас 60 секунд. Говорите вслух, без жестов, переводов и однокоренных слов. Свайп вверх за угаданное слово даёт одно очко. Свайп вниз пропускает слово и снимает одно очко. В режиме «Один объясняет всем» каждый получает по очку за каждое объяснённое слово, включая последнее. За неугаданное последнее слово штрафа нет.</li>
    <li><b>Последнее слово для всех</b>Когда минута закончится, продолжайте объяснять. Отвечать могут все команды. Объясняющий отмечает первого угадавшего или «Никто». За «Никто» штрафа нет.</li>
    <li><b>Побеждает игрок или команда с наибольшим счётом</b>В режиме одного круга каждый объясняет хотя бы раз. При игре на очки после достижения цели у всех должно быть поровну ходов. При ничьей за первое место все получают ещё по ходу.</li>
  </ol>
}

export default function AliasPage() {
  const game = useAlias()
  useRoomInvite(game, !game.loading)
  const { room, act, loading, offline, busy, host } = game
  const [dialog, open] = useState('')
  const close = () => open('')
  const lobby = !room || room.phase === 'lobby'
  useEffect(() => {
    window.scrollTo(0, 0)
  }, [room?.code, room?.local, room?.phase])
  return <MotionConfig reducedMotion="user">
    <div className="al al-page al-stack">
      <header className="al-row al-top">
        <b><MessagesSquare size={19} />{room ? 'Алиас' : 'Игры'}</b>
        <div className="al-row">
          {lobby && !loading && <button onClick={() => open('Мои паки')}><Layers />Мои паки</button>}
          <button onClick={() => open('Как играть')}><BookOpen />Правила</button>
          {room && <button aria-label="Выйти" onClick={() => open('Выйти из игры?')}><LogOut /></button>}
        </div>
      </header>
      {offline && <div role="alert">Нет связи с комнатой. Пробуем подключиться…</div>}
      {room?.claim && <button className="al-alt" onClick={() => act('claim')}>Ведущий вне сети · Стать ведущим</button>}
      {loading ? <Loader className="min-h-72" label="Загружаем слова…" /> :
        <Motion.div key={room?.phase || 'home'} initial={{ y: 7, opacity: 0 }} animate={{ y: 0, opacity: 1 }}
          transition={{ duration: .18 }} className="al-stack">
          {!room ? <Home {...game} /> : lobby ? <Lobby {...game} open={open} /> : <Match {...game} />}
        </Motion.div>}
    </div>
    <Dialog.Root open={!!dialog} onOpenChange={v => !v && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
        <Dialog.Content className="al al-dialog al-stack" aria-describedby={undefined}>
          <div className="al-row">
            <Dialog.Title>{dialog}</Dialog.Title>
            <Dialog.Close aria-label="Закрыть"><X /></Dialog.Close>
          </div>
          {dialog === 'Как играть' ? <Rules /> : dialog === 'Мои паки' ?
            <Library {...game} close={close} /> : <>
              <p>{room?.local ? 'Партия на этом телефоне завершится.' : 'Во время партии вернуться по коду нельзя.'}</p>
              {host && !lobby && <button className="al-alt" disabled={busy} onClick={async () => {
                if (await act('reset')) close()
              }}>Вернуть всех в лобби</button>}
              <button className="al-main" disabled={busy} onClick={async () => {
                if (await act('leave')) close()
              }}>Выйти из игры</button>
            </>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  </MotionConfig>
}
