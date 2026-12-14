import { useEffect, useState } from 'react'
import { motion as Motion } from 'framer-motion'
import { Check, EyeOff, MapPin, MapPinOff } from 'lucide-react'
import agent from './agent.svg'
import local from './local.svg'

function Seal() {
  return <svg className="dossier-seal" viewBox="0 0 220 220" fill="none" stroke="currentColor" aria-hidden="true">
    <g className="dossier-dial">
      <circle cx="110" cy="110" r="95" strokeDasharray="1 5.218" strokeWidth="7" />
      {Array.from({ length: 12 }, (_, i) =>
        <path key={i} transform={`rotate(${i * 30} 110 110)`} d="M110 6 114 14 110 25 106 14Z" fill="currentColor" />)}
    </g>
    <circle cx="110" cy="110" r="88" />
    <circle cx="110" cy="110" r="83" strokeWidth=".5" />
    <path d="m110 31 79 79-79 79-79-79zM110 43l67 67-67 67-67-67z" opacity=".65" />
    <path d="M110 49v14m0 94v14M74 63l12 12m48 70 12 12M74 157l12-12m48-70 12-12" strokeWidth="2" />
    <path d="M48 110Q110 46 172 110Q110 174 48 110Z" fill="currentColor" />
    <circle cx="110" cy="110" r="29" fill="var(--color-slate-950)" />
    <circle cx="110" cy="110" r="23" strokeWidth="4" strokeDasharray="1 3" />
    <path d="m110 90 5 15 15 5-15 5-5 15-5-15-15-5 15-5z" fill="currentColor" />
  </svg>
}

export default function RoleCard({ room, act, busy, me, pass = false }) {
  const [shown, setShown] = useState(false)
  const [seen, setSeen] = useState(false)
  const deal = room.phase === 'deal'
  const role = room.spy ? 'Шпион' : 'Мирный'
  const place = room.spy ? 'Место неизвестно' : room.location
  const hint = room.spy ? 'Узнайте место по ответам' : 'Не называйте место вслух'
  const number = String(room.me).padStart(2, '0')
  useEffect(() => {
    function hide() { setShown(false) }
    document.addEventListener('visibilitychange', hide)
    window.addEventListener('pagehide', hide)
    return () => {
      document.removeEventListener('visibilitychange', hide)
      window.removeEventListener('pagehide', hide)
    }
  }, [])

  return <>
    <Motion.button type="button" initial={deal ? { rotate: -8, scale: .8, opacity: 0 } : false}
      animate={{ rotate: 0, scale: 1, opacity: 1 }} transition={{ type: 'spring', stiffness: 280, damping: 20 }}
      className={'spy-card' + (deal ? '' : ' short')} aria-pressed={shown}
      aria-label={shown ? `${role}. ${place}. ${hint}. Скрыть роль` : 'Открыть роль'}
      disabled={busy} onClick={() => {
        if (pass && !shown) navigator.vibrate?.(18)
        setSeen(true)
        setShown(!shown)
      }}>
      <span className="spy-flip">
        <span className="spy-back" aria-hidden={shown}>
          {deal && <span className="dossier-id">Досье №{number}</span>}
          <Seal />
          <span className="dossier-open">{pass ? 'Это я · Открыть' : deal ? 'Открыть досье' : 'Посмотреть свою роль'}</span>
          {deal && <small>Только для вас</small>}
        </span>
        <span className={'spy-front ' + (room.spy ? 'agent' : 'local')} aria-hidden={!shown}>
          <img className="dossier-art" src={room.spy ? agent : local} alt="" draggable="false" />
          {deal && <span className="dossier-id">Досье №{number}</span>}
          <span className="dossier-info">
            <b>{role}</b>
            <span className="dossier-place">
              {room.spy ? <MapPinOff size={16} /> : <MapPin size={16} />}
              {place}
            </span>
            {deal && <small>{hint}</small>}
          </span>
          {deal && <span className="dossier-hide"><EyeOff size={13} /> Нажмите, чтобы скрыть</span>}
        </span>
      </span>
    </Motion.button>
    {deal && <button className="spy-main" disabled={busy || me.ready || !seen} onClick={() => {
      setShown(false)
      act('ready', { seat: me.seat })
    }}><Check size={18} /> {pass ? 'Скрыть и передать' : me.ready ? 'Ждём остальных' : 'Я запомнил роль'}</button>}
  </>
}
