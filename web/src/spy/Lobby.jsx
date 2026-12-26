import Theme from '../party/Theme'
import { useState } from 'react'
import { motion as Motion } from 'framer-motion'
import {
  ArrowRight, ChevronRight, Globe2, KeyRound, LockKeyhole,
  Plus, Radio, Users, UserPlus,
} from 'lucide-react'
import RoomInvite from '../party/RoomInvite'
import { normalizeCode } from '../party/links'
import { Settings } from './Table'

export function Lobby({ data, busy, act }) {
  const [settings, setSettings] = useState({ private: false, count: 1 })
  const [code, setCode] = useState(() => normalizeCode(new URLSearchParams(location.search).get('code')))
  function change(patch) { setSettings({ ...settings, ...patch }) }
  return <>
    <div className="spy-columns">
      <section className="spy-panel">
        <h2><Plus /> Новая комната</h2>
        <div className="spy-segment spy-wide">
          <button aria-pressed={!settings.private} onClick={() => change({ private: false })}><Globe2 size={16} /> Открытая</button>
          <button aria-pressed={settings.private} onClick={() => change({ private: true })}><LockKeyhole size={16} /> По коду</button>
        </div>
        <Settings value={settings} change={change} busy={busy} />
        <Motion.button whileTap={{ scale: 0.97 }} className="spy-main" disabled={busy} onClick={() => act('create', settings)}>
          Создать комнату <ArrowRight size={18} />
        </Motion.button>
      </section>
      <div className="spy-stack">
        <form className="spy-panel" onSubmit={e => { e.preventDefault(); act('join', { code }) }}>
          <h2><KeyRound /> Войти по коду</h2>
          <div className="spy-row">
            <input aria-label="Код комнаты" className="spy-code" placeholder="Код из 6 знаков" value={code}
              autoComplete="off" autoCapitalize="characters" onChange={e => setCode(normalizeCode(e.target.value))} />
            <button className="spy-alt" disabled={busy || code.length !== 6}>Войти <ArrowRight size={16} /></button>
          </div>
        </form>
        <section className="spy-panel">
          <h2><Globe2 /> Открытые комнаты <span className="spy-tag">{data.rooms.length}</span></h2>
          {!data.rooms.length && <div className="spy-empty">
            <span className="spy-radar"><Radio size={22} /></span>
            <p>Открытых комнат пока нет</p>
          </div>}
          {data.rooms.map(r =>
            <button className="spy-join" key={r.code} disabled={busy} onClick={() => act('join', { code: r.code })}>
              <span><b>{r.owner}</b><small>Шпионов · {r.count || '?'}</small></span>
              <Users size={15} /> {r.size}/12 <ChevronRight size={18} />
            </button>)}
        </section>
      </div>
    </div>
  </>
}

function Guests({ room, act, busy }) {
  const [name, setName] = useState('')
  const full = room.size >= 12
  async function add(e) {
    e.preventDefault()
    if (await act('add_guest', { name })) setName('')
  }
  return <form className="spy-panel" onSubmit={add}>
    <h2><UserPlus /> Гости на этом телефоне</h2>
    {room.seats.slice(1).map(seat => {
      const guest = room.roster.find(p => p.seat === seat)
      return <div key={seat} className="spy-row">
        <b>№{seat} · {guest.name}</b>
        <button type="button" className="spy-link" disabled={busy}
          onClick={() => act('remove_guest', { seat })}>Убрать</button>
      </div>
    })}
    {full ? <p>Все места заняты</p> : <div className="spy-row">
      <input aria-label="Имя гостя" placeholder="Имя гостя" value={name} maxLength={28} onChange={e => setName(e.target.value)} />
      <button className="spy-alt" disabled={busy || !name.trim()}><Plus size={16} /> Добавить</button>
    </div>}
  </form>
}

export function Waiting({ data, busy, act }) {
  const { room, invite } = data
  const missing = Math.max(3, room.count) - room.size
  return <>
    <section className="spy-panel">
      <h2>{room.private ? <LockKeyhole /> : <Globe2 />} {room.private ? 'Вход по коду' : 'Открытая комната'}</h2>
      <details key={JSON.stringify(data.places)}><summary>Локации · {data.places.length}</summary>{data.places.join(" · ")}</details>
      <RoomInvite game="spy" code={room.code} invite={invite}
        className="spy-row" codeClass="spy-ticket" buttonClass="spy-alt" />
      {room.me === room.host ? <>
        <Settings value={room} busy={busy} change={patch => act('settings', patch)} />
        <Theme game="spy" disabled={busy} apply={cards => act("places", { cards })} />
        <button className="spy-alt" disabled={busy} onClick={() => act("places", { cards: [] })}>Стандартные места</button>
        <button className="spy-main" disabled={busy || missing > 0} onClick={() => act('start')}>
          {missing > 0 ? 'Ждём ещё · ' + missing : 'Раздать роли'} <ArrowRight size={17} />
        </button>
      </> : <>
        <p>{room.count ? 'Шпионов · ' + room.count : 'Число шпионов скрыто'}</p>
        <p className="spy-hint">Ждём ведущего</p>
      </>}
    </section>
    <Guests room={room} busy={busy} act={act} />
  </>
}
