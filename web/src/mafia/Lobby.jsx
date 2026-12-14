import { useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ArrowRight, Check, Copy, Crown, Layers, Link, Minus, Plus, Smartphone, Trash2, UserPlus, Users, X } from 'lucide-react'
import { useToast } from '../context/useToast'
import { Portrait, RoleInfo } from './Cards'
import Deck, { Upload } from './Deck'
import { ProtectedAction } from './Handoff'

export function Start({ rules, act, busy }) {
  const [params, setParams] = useSearchParams()
  const [code, setCode] = useState(params.get('code') || '')
  async function enter(action) {
    if (await act(action, { code })) {
      params.delete('code')
      setParams(params, { replace: true })
    }
  }
  return (
    <>
      <div className="mf-entry">
        <div className="mf-create">
          <button className="mf-btn mf-primary" disabled={busy} onClick={() => enter('create')}>
            <Plus size={19} />Создать комнату
          </button>
          <button className="mf-btn" disabled={busy} onClick={() => enter('local')}>
            <Smartphone size={17} />Один телефон
          </button>
        </div>
        <span className="mf-or">или</span>
        <form className="flex gap-2 min-w-0" onSubmit={e => { e.preventDefault(); enter('join') }}>
          <input aria-label="Код комнаты" className="mf-input mf-code" placeholder="Код комнаты" autoComplete="off"
            maxLength={6} value={code} onChange={e => setCode(e.target.value.trim().toUpperCase())} />
          <button className="mf-btn" disabled={busy || code.length !== 6}>Войти <ArrowRight size={17} /></button>
        </form>
      </div>
      <section>
        <div className="flex justify-between items-center">
          <h2>Роли</h2>
          <Deck rules={rules} />
        </div>
        <div className="mf-gallery">
          {rules.classic.cards.map(card => (
            <RoleInfo key={card.name} card={card} className="mf-tile">
              <Portrait {...card} />{card.name}
            </RoleInfo>
          ))}
        </div>
      </section>
    </>
  )
}

function Invitation({ room, invite }) {
  const toast = useToast()
  const link = invite || location.origin + '/mafia?code=' + room.code
  const [fallback, setFallback] = useState('')
  async function copy(value) {
    try {
      await navigator.clipboard.writeText(value)
      toast.success(value === link ? 'Ссылка скопирована' : 'Код скопирован')
    } catch {
      setFallback(value)
    }
  }
  return (
    <div className="mf-invite">
      <div className="flex justify-between gap-2 items-center">
        <div>
          <div className="mf-label">Код комнаты</div>
          <button className="flex items-center gap-2 font-bold text-2xl tracking-widest" onClick={() => copy(room.code)}>
            {room.code}<Copy size={16} />
          </button>
        </div>
        <button className="mf-btn" onClick={() => copy(link)}><Link size={16} />Пригласить</button>
      </div>
      {fallback && <input aria-label="Для копирования" className="mf-input mt-2" value={fallback} readOnly onFocus={e => e.target.select()} />}
    </div>
  )
}

function CustomRole({ act, busy }) {
  const [image, setImage] = useState(null)
  const [reading, setReading] = useState(false)
  const [adding, setAdding] = useState(false)
  if (!adding) return (
    <button className="mf-btn w-full mt-3" onClick={() => setAdding(true)}><Plus size={17} />Своя роль</button>
  )
  async function submit(e) {
    e.preventDefault()
    const { name, text } = Object.fromEntries(new FormData(e.target))
    if (await act('add', { name, text, image })) {
      setImage(null)
      setAdding(false)
    }
  }
  return (
    <form className="space-y-2 mt-3" onSubmit={submit}>
      <input className="mf-input" name="name" aria-label="Название роли" placeholder="Название роли" maxLength={32} required />
      <textarea className="mf-input" name="text" aria-label="Описание роли" placeholder="Описание роли" maxLength={240} />
      <div className="flex items-center gap-2">
        {image && <Portrait className="w-12" image={'data:image/jpeg;base64,' + image} />}
        <Upload label={image ? 'Заменить фото' : 'Свой портрет'} onUpload={setImage} onReading={setReading} />
        {image && <button type="button" className="mf-icon" aria-label="Удалить портрет" onClick={() => setImage(null)}><Trash2 size={16} /></button>}
      </div>
      <div className="flex gap-2">
        <button type="button" className="mf-btn" onClick={() => { setImage(null); setAdding(false) }}>Отмена</button>
        <button className="mf-btn mf-primary flex-1" disabled={busy || reading}>Добавить</button>
      </div>
    </form>
  )
}

function Counter({ card, act, room, busy }) {
  const { name, count, art } = card
  const change = delta => act('count', { name, count: count + delta })
  return (
    <div className="mf-row">
      <Portrait {...card} />
      <div className="flex-1 min-w-0">
        <b>{name}</b>
        {art === 1 && (room.auto
          ? <span className="block mf-muted">Автоматически</span>
          : <button className="block text-xs mf-gold" disabled={busy} onClick={() => act('auto')}>Заполнить остаток</button>)}
        {art == null && <span className="block mf-muted">{card.text}</span>}
      </div>
      {art == null && <button className="mf-icon" aria-label={'Удалить ' + name} disabled={busy} onClick={() => act('remove', { name })}><Trash2 size={16} /></button>}
      <div className="mf-counter">
        <button aria-label={'Убавить ' + name} disabled={busy || !count} onClick={() => change(-1)}><Minus size={16} /></button>
        {count}
        <button aria-label={'Прибавить ' + name} disabled={busy || count >= room.limit} onClick={() => change(1)}><Plus size={16} /></button>
      </div>
    </div>
  )
}

function LocalHost({ host, players, act }) {
  const [changing, setChanging] = useState(false)
  function swap(e) {
    e.preventDefault()
    const fields = Object.fromEntries(new FormData(e.currentTarget))
    if (act('swap_host', fields)) setChanging(false)
  }
  return (
    <>
      <div className="mf-line flex-wrap">
        <Smartphone /><b>Один телефон</b>
        {!!players.length && !changing && (
          <button className="mf-muted underline" onClick={() => setChanging(true)}>Сменить ведущего</button>
        )}
      </div>
      {host.named && <div className="mf-line mt-2"><Crown />Ведущий · {host.name}</div>}
      {changing && !!players.length && (
        <form className="space-y-3 mt-3" onSubmit={swap}>
          <label className="block mf-label">Новый ведущий
            <select className="mf-input mt-2" name="name" required>
              {players.map(p => <option key={p.name}>{p.name}</option>)}
            </select>
          </label>
          {!host.named && <label className="block mf-label">Имя прежнего ведущего
            <input className="mf-input mt-2" name="former" maxLength={32} required />
          </label>}
          <div className="flex gap-2">
            <button type="button" className="mf-btn" onClick={() => setChanging(false)}>Отмена</button>
            <button className="mf-btn mf-primary flex-1">Поменяться</button>
          </div>
        </form>
      )}
      <p className="mf-muted mt-2">При выходе со страницы комната исчезнет.</p>
    </>
  )
}

function GuestEntry({ room, act, busy, list }) {
  const [name, setName] = useState('')
  if (room.members.length > room.limit) return null
  async function add(e) {
    e.preventDefault()
    if (!name.trim() || busy) return
    const input = e.currentTarget.elements.guest
    if (await act('guest', { name: name.trim() })) {
      setName('')
      input.focus()
      requestAnimationFrame(() => {
        if (list.current) list.current.scrollTop = list.current.scrollHeight
      })
    }
  }
  return (
    <form className="flex gap-2 mt-3" onSubmit={add}>
      <input className="mf-input" name="guest" maxLength={32} placeholder={room.local ? 'Имя игрока' : 'Гость без подключения'}
        aria-label="Имя игрока" autoComplete="off" value={name} onChange={e => setName(e.target.value)} />
      <button className="mf-btn" aria-label="Добавить игрока" disabled={busy || !name.trim()}><UserPlus size={19} /></button>
    </form>
  )
}

function Setup({ room, act, busy }) {
  const count = room.cards.reduce((sum, c) => sum + c.count, 0)
  const players = room.members.length - 1
  const guests = room.members.some(m => m.guest)
  const disabled = busy || count !== players || !players
  const dealButton = (
    <button className="mf-btn mf-primary" disabled={disabled} onClick={guests ? undefined : () => act('deal')}>
      <Layers size={18} />Раздать карты
    </button>
  )
  return (
    <section className="mf-box">
      {!room.local && <label className="block mf-label mb-4">Портреты
        <select className="mf-input mt-2" value={room.selected || ''} disabled={busy}
          onChange={e => act('select', { token: e.target.value || null })}>
          <option value="">Встроенная колода</option>
          {room.offers.map(o => <option key={o.token} value={o.token}>{o.name} · {o.count} фото</option>)}
        </select>
      </label>}
      <h2 className="mb-3">Состав колоды</h2>
      {room.cards.map(card => (
        <Counter key={card.name} {...{ card, room, act, busy }} />
      ))}
      <CustomRole act={act} busy={busy} />
      <div className="mf-deal">
        <span className="mf-line">Карт {count} · Игроков {players}{count === players && count > 0 && <Check size={18} />}</span>
        {guests
          ? <ProtectedAction act={act} busy={busy} disabled={disabled}>{dealButton}</ProtectedAction>
          : dealButton}
      </div>
    </section>
  )
}

export default function Lobby(props) {
  const { room, act, busy } = props
  const list = useRef(null)
  const host = room.members.find(m => m.host)
  const players = room.members.filter(m => !m.host)
  return (
    <div className="mf-columns">
      <section className="space-y-4">
        {!room.local && <Invitation {...props} />}
        <div className="mf-box">
          {room.local ? <LocalHost {...{ host, players, act }} /> : host ? (
            <div className="mf-line flex-wrap">
              <Crown /><b>Ведущий · {host.me ? 'Вы' : host.name}</b>
              {room.host && <button className="mf-muted underline" disabled={busy} onClick={() => act('resign')}>Уступить место</button>}
            </div>
          ) : (
            <button className="mf-btn mf-primary w-full" disabled={busy} onClick={() => act('host')}>
              <Crown size={18} />Стать ведущим
            </button>
          )}
          <div className="flex flex-wrap items-center justify-between gap-2 mt-5 mb-2">
            <h2 className="mf-line"><Users />Игроки · {players.length}</h2>
            <Deck {...props} />
          </div>
          <ol ref={list} className="mf-seats max-h-56 overflow-y-auto">
            {players.map((person, i) => <li key={i}>
              <span>{i + 1}</span>{person.name}{person.me && <b className="mf-gold">Вы</b>}
              {person.guest && !room.local && <small className="mf-gold">Гость</small>}
              {person.guest && room.host && <button className="ml-auto p-2" aria-label={'Убрать ' + person.name}
                disabled={busy} onClick={() => act('remove_guest', { name: person.name })}><X size={16} /></button>}
            </li>)}
          </ol>
          {room.host && <GuestEntry list={list} {...props} />}
        </div>
      </section>
      {room.host ? <Setup {...props} /> : (
        <div className="mf-box text-center">
          <Portrait art={8} className="mx-auto w-28 mb-5" />
          <h2>{host ? 'Ждём раздачу' : 'Собираем компанию'}</h2>
        </div>
      )}
    </div>
  )
}
