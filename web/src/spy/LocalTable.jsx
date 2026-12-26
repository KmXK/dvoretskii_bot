import Theme from '../party/Theme'
import { useEffect, useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import {
  ArrowRight, Check, Globe2, LockKeyhole, LogOut, MapPin, Minus, Plus, Smartphone, Users, Vote,
} from 'lucide-react'
import { createLocalGame, categories, localAction, localView } from './localGame'
import { Hero, People, Settings, Sheet } from './Table'
import { Match } from './Match'

function Setup({ config, change, start, onOnline }) {
  const { names, groups, secret } = config
  function resize(size) {
    const next = Array.from({ length: size }, (_, i) => names[i] ?? '')
    change({ names: next, count: Math.min(config.count, size) })
  }
  return <>
    <Hero />
    {onOnline && <div className="spy-segment spy-wide">
      <button onClick={onOnline}><Globe2 size={16} /> Онлайн</button>
      <button aria-pressed="true"><Smartphone size={16} /> Один телефон</button>
    </div>}
    <div className="spy-columns">
      <section className="spy-panel">
        <div className="spy-row">
          <h2><Users /> Игроки</h2>
          <div className="spy-step">
            <button aria-label="Убрать игрока" disabled={names.length <= 3} onClick={() => resize(names.length - 1)}><Minus size={16} /></button>
            <strong>{names.length}</strong>
            <button aria-label="Добавить игрока" disabled={names.length >= 12} onClick={() => resize(names.length + 1)}><Plus size={16} /></button>
          </div>
        </div>
        <div className="spy-names">{names.map((name, i) =>
          <input key={i} value={name} placeholder={'Игрок ' + (i + 1)} aria-label={'Игрок ' + (i + 1)}
            autoComplete="off" maxLength={28} onChange={e => change({ names: names.map((n, j) => i === j ? e.target.value : n) })} />
        )}</div>
        <p className="spy-hint">Имена необязательны.</p>
        <Settings value={config} limit={names.length} change={change} />
      </section>
      <section className="spy-panel">
        <Theme game="spy" apply={custom => change({ custom })} />
        {config.custom ? <>
          <details key={JSON.stringify(config.custom)}><summary>Места от ИИ · {config.custom.length}</summary>{config.custom.join(" · ")}</details>
          <button className="spy-alt" onClick={() => change({ custom: null })}>Стандартные места</button>
        </> : <>
        <h2><MapPin /> Локации <span className="spy-tag">{groups.flatMap(g => categories[g]).length}</span></h2>
        <div className="spy-row spy-groups">{Object.keys(categories).map(group => {
          const selected = groups.includes(group)
          return <button key={group} className="spy-chip" aria-pressed={selected} disabled={selected && groups.length === 1}
            onClick={() => change({ groups: selected ? groups.filter(g => g !== group) : [...groups, group] })}>
            {selected && <Check size={14} />}{group}
          </button>
        })}</div>
        </>}
        <h2><Vote /> Голосование</h2>
        <div className="spy-segment spy-wide">
          <button aria-pressed={secret} onClick={() => change({ secret: true })}><LockKeyhole size={15} /> Тайное</button>
          <button aria-pressed={!secret} onClick={() => change({ secret: false })}><Users size={15} /> Открытое</button>
        </div>
        {!secret && <p className="spy-hint">Голосование вслух. В игре отмечается только выбывший.</p>}
        <button className="spy-main" onClick={start}>Раздать роли <ArrowRight size={17} /></button>
        <p className="spy-hint">Игра работает без сети. При закрытии или обновлении страницы партия сбросится.</p>
      </section>
    </div>
  </>
}

export default function LocalTable({ onOnline }) {
  const [config, setConfig] = useState({ names: Array(5).fill(''), count: 1, groups: Object.keys(categories), secret: true })
  const [game, setGame] = useState(null)
  const data = game && localView(game)
  useEffect(() => { window.scrollTo(0, 0) }, [game?.stage, data?.room.turn])

  function start() { setGame(createLocalGame(config)) }
  function act(action, extra) {
    if (action === 'reset') start()
    else setGame(localAction(game, action, extra))
  }
  if (!game) return <Setup config={config} change={patch => setConfig(prev => ({ ...prev, ...patch }))}
    start={start} onOnline={onOnline} />
  const handoff = game.phase === 'deal' || (game.phase === 'vote' && game.secret)
  return <>
    <div className="spy-row">
      <h2><Smartphone /> Один телефон</h2>
      {game.phase === 'end' ? <button className="spy-link" onClick={() => setGame(null)}>Настройки</button> :
        <Sheet trigger={<><LogOut size={15} /> Выйти</>} title="Завершить партию?">
          <p>Карты и голоса сбросятся. Имена и настройки останутся.</p>
          <Dialog.Close asChild><button className="spy-main" onClick={() => setGame(null)}>К настройкам</button></Dialog.Close>
        </Sheet>}
    </div>
    <div className={handoff ? 'spy-handoff' : 'spy-columns'}>
      <Match data={data} act={act} />
      {!handoff && <People room={data.room} />}
    </div>
  </>
}
