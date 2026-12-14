import { useState } from 'react'
import { motion as Motion } from 'framer-motion'
import {
  ArrowRight, ChevronRight, Copy, Globe2, KeyRound, LockKeyhole,
  Plus, Radio, Send, Users, UserPlus,
} from 'lucide-react'
import { useToast } from '../context/useToast'
import { useAuth } from '../context/useAuth'
import { Settings } from './Table'

export function Lobby({ data, busy, act }) {
  const [settings, setSettings] = useState({ private: false, count: 1 })
  const [code, setCode] = useState(() => new URLSearchParams(location.search).get('code')?.toUpperCase().slice(0, 6) || '')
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
              autoComplete="off" autoCapitalize="characters" onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-Z2-9]/g, '').slice(0, 6))} />
            <button className="spy-alt" disabled={busy || code.length !== 6}>Войти <ArrowRight size={16} /></button>
          </div>
        </form>
        <section className="spy-panel">
          <h2><Globe2 /> Открытые комнаты <span className="spy-tag">{data.rooms.length}</span></h2>
          {!data.rooms.length && <div className="spy-empty">
            <span className="spy-radar"><Radio size={22} /></span>
            <p>Пока тихо в эфире<br /><small>Новые комнаты появятся здесь</small></p>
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
    <p className="spy-hint">У каждого своя карта и голос. Передавайте телефон по очереди.</p>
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
  const toast = useToast()
  const { webApp, mode } = useAuth()
  const missing = Math.max(3, room.count) - room.size
  async function copy() {
    try {
      await navigator.clipboard.writeText(room.code)
      toast.success('Код скопирован')
    } catch { toast.info('Код комнаты · ' + room.code) }
  }
  function share() {
    const url = invite || location.origin + '/spy?code=' + room.code
    const text = 'Сыграем в «Шпиона»? Код комнаты ' + room.code
    const link = 'https://t.me/share/url?' + new URLSearchParams({ url, text })
    if (mode === 'miniapp') webApp.openTelegramLink(link)
    else window.open(link, '_blank', 'noopener,noreferrer')
  }
  return <>
    <section className="spy-panel">
      <h2>{room.private ? <LockKeyhole /> : <Globe2 />} {room.private ? 'Вход по коду' : 'Открытая комната'}</h2>
      <div className="spy-row">
        <button className="spy-ticket" onClick={copy} aria-label={'Скопировать код ' + room.code}>{room.code} <Copy size={17} /></button>
        <button className="spy-alt" onClick={share}><Send size={16} /> Пригласить</button>
      </div>
      {room.me === room.host ? <>
        <Settings value={room} busy={busy} change={patch => act('settings', patch)} />
        <button className="spy-main" disabled={busy || missing > 0} onClick={() => act('start')}>
          {missing > 0 ? 'Ждём ещё · ' + missing : 'Раздать роли'} <ArrowRight size={17} />
        </button>
      </> : <>
        <p>{room.count ? 'Шпионов · ' + room.count : 'Число шпионов скрыто'}</p>
        <p className="spy-hint">Ведущий начнёт партию, когда все соберутся.</p>
      </>}
    </section>
    <Guests room={room} busy={busy} act={act} />
  </>
}
