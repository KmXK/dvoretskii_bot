import { useState } from 'react'
import { motion as Motion } from 'framer-motion'
import {
  ArrowRight, Check, ChevronRight, Copy, Dices, Globe2, KeyRound, LockKeyhole,
  Minus, Plus, Radio, Send, Timer, Users,
} from 'lucide-react'
import { useToast } from '../context/useToast'
import { useAuth } from '../context/useAuth'
import Poster from './Poster'

function Settings({ value, change, busy }) {
  const { count, minutes } = value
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
        <button aria-label="На одного больше" disabled={busy || count >= 12} onClick={() => change({ count: count + 1 })}><Plus size={16} /></button>
      </div>
    </div>
    <p className="spy-hint">{fixed
      ? 'Все увидят число шпионов. Можно выбрать хоть весь стол.'
      : 'От одного до всех. Точное число узнаете только в финале.'}</p>
    <div className="spy-row">
      <b>Обсуждение</b>
      <div className="spy-segment">{[3, 5, 8, 12].map(m =>
        <button key={m} disabled={busy} aria-pressed={minutes === m} onClick={() => change({ minutes: m })}>{m} мин</button>)}</div>
    </div>
  </>
}

export function Lobby({ data, busy, act }) {
  const [settings, setSettings] = useState({ private: false, count: 1, minutes: 5 })
  const [code, setCode] = useState(() => new URLSearchParams(location.search).get('code')?.toUpperCase().slice(0, 6) || '')
  function change(patch) { setSettings({ ...settings, ...patch }) }
  return <>
    <div className="spy-hero">
      <Poster />
      <div>
        <small><Radio size={15} /> 3–12 игроков</small>
        <h1>Шпион</h1>
        <p>Вычисли чужого.<br />Или сыграй своего.</p>
      </div>
    </div>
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
              <span><b>{r.owner}</b><small>Шпионов · {r.count || '?'} · {r.minutes} мин</small></span>
              <Users size={15} /> {r.size}/12 <ChevronRight size={18} />
            </button>)}
        </section>
      </div>
    </div>
  </>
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
  return <section className="spy-panel">
    <h2>{room.private ? <LockKeyhole /> : <Globe2 />} {room.private ? 'Вход по коду' : 'Открытая комната'}</h2>
    <div className="spy-row">
      <button className="spy-ticket" onClick={copy} aria-label={'Скопировать код ' + room.code}>{room.code} <Copy size={17} /></button>
      <button className="spy-alt" onClick={share}><Send size={16} /> Пригласить</button>
    </div>
    {room.me === room.host ? <>
      <Settings value={room} busy={busy} change={patch => act('settings', { count: room.count, minutes: room.minutes, ...patch })} />
      <button className="spy-main" disabled={busy || missing > 0} onClick={() => act('start')}>
        {missing > 0 ? 'Ждём ещё · ' + missing : 'Раздать роли'} <ArrowRight size={17} />
      </button>
    </> : <>
      <p className="spy-row"><Timer size={17} /> {room.minutes} мин · {room.count ? 'Шпионов · ' + room.count : 'Число шпионов скрыто'}</p>
      <p className="spy-hint">Ведущий начнёт партию, когда все соберутся.</p>
    </>}
  </section>
}
