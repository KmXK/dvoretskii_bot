import { useState } from 'react'
import {
  ArrowRight, Check, Copy, Crown, KeyRound, Layers, Pencil, Plus, Send, Smartphone, Users, X,
} from 'lucide-react'
import { useToast } from '../context/useToast'
import { useAuth } from '../context/useAuth'
import { Bubbles, Logo } from './Art'
import { Categories } from './Packs'
import { teams } from './teams'

export function Home({ allPacks, act, busy, offline }) {
  const [pack, pick] = useState('warmup')
  const [code, setCode] = useState(() => new URLSearchParams(location.search).get('code')?.toUpperCase().slice(0, 6) || '')
  return <>
    <div className="al-hero">
      <div>
        <h1><span className="sr-only">Алиас</span><Logo /></h1>
        <p>Объясни больше слов<br />за одну минуту</p>
        <small>4–20 игроков <span>✦</span> 2–4 команды</small>
      </div>
      <Bubbles />
    </div>
    <section className="al-actions">
      <button className="al-main" disabled={busy || offline} onClick={() => act('create', { pack })}>
        <Users /><span>Создать комнату<small>Телефоны и гости</small></span><ArrowRight />
      </button>
      <button className="al-alt" disabled={busy} onClick={() => act('phone', { pack })}>
        <Smartphone /><span>Один телефон<small>Можно без сети</small></span><ArrowRight />
      </button>
      <form className="al-join" onSubmit={e => { e.preventDefault(); act('join', { code }) }}>
        <KeyRound size={18} />
        <input aria-label="Код комнаты" placeholder="Код комнаты" autoComplete="off" autoCapitalize="characters"
          value={code} onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-Z2-9]/g, '').slice(0, 6))} />
        <button disabled={busy || offline || code.length !== 6}>Войти<ArrowRight /></button>
      </form>
    </section>
    <div className="al-row al-section"><h2>Категории</h2><small>{Object.values(allPacks).reduce((sum, p) => sum + p.words.length, 0)} карточек</small></div>
    <Categories allPacks={allPacks} picked={pack} choose={pick} />
  </>
}

function Invite({ room, invite }) {
  const { webApp, mode } = useAuth()
  const toast = useToast()
  async function copy() {
    try {
      await navigator.clipboard.writeText(room.code)
      toast.success('Код скопирован')
    } catch { toast.info('Код комнаты · ' + room.code) }
  }
  function share() {
    const url = invite || location.origin + '/alias?code=' + room.code
    const text = 'Сыграем в Алиас? Код комнаты ' + room.code
    const link = 'https://t.me/share/url?' + new URLSearchParams({ url, text })
    if (mode === 'miniapp') webApp.openTelegramLink(link)
    else window.open(link, '_blank', 'noopener,noreferrer')
  }
  return <div className="al-row al-invite">
    <button onClick={copy} className="al-code">{room.code} <Copy /></button>
    <button onClick={share}><Send />Пригласить</button>
  </div>
}

function Person({ player: p, room, busy, act, host }) {
  const [edit, setEdit] = useState(false)
  const [name, setName] = useState('')
  const canEdit = host || p.device === room.me
  const guest = p.device !== p.id
  const device = guest && room.players.find(x => x.id === p.device)
  if (edit) return <form className="al-row" onSubmit={async e => {
    e.preventDefault()
    if (await act('rename', { id: p.id, name: name.trim() })) setEdit(false)
  }}>
    <input autoFocus aria-label="Имя игрока" value={name} onChange={e => setName(e.target.value)} maxLength={28} />
    <button aria-label="Сохранить имя" disabled={!name.trim() || busy}><Check /></button>
    <button type="button" aria-label="Отменить" onClick={() => setEdit(false)}><X /></button>
  </form>
  return <div className="al-person">
    <span>
      <b>{p.name} {!room.local && (room.host === p.id && <Crown size={13} />)}</b>
      {!room.local && <small>{p.offline ? 'Нет связи' : guest ? 'Гость · ' + device?.name : p.id === room.me ? 'Вы' : ''}</small>}
    </span>
    {canEdit && <>
      <button aria-label={'Изменить имя ' + p.name} onClick={() => { setName(p.name); setEdit(true) }}><Pencil /></button>
      <select aria-label={'Команда · ' + p.name} value={p.team} disabled={busy}
        onChange={e => act('move', { id: p.id, team: Number(e.target.value) })}>
        {teams.slice(0, room.teams).map(({ title }, t) => <option value={t} key={t}>{title}</option>)}
      </select>
      {host && p.offline && !guest && <button disabled={busy} aria-label={'Убрать ' + p.name}
        onClick={() => {
          if (window.confirm('Убрать игрока и его гостей из комнаты?')) act('dismiss', { id: p.id })
        }}><X /></button>}
      {(room.local || guest) && <button disabled={busy} aria-label={'Убрать ' + p.name}
        onClick={() => act('remove', { id: p.id })}><X /></button>}
    </>}
  </div>
}

export function Lobby(props) {
  const { room, host, act, busy, allPacks, open } = props
  const [name, setName] = useState('')
  const groups = teams.slice(0, room.teams).map((_, i) => room.players.filter(p => p.team === i))
  const ready = groups.every(g => g.length >= 2)
  return <>
    <div className="al-row"><h1>{room.local ? 'Один телефон' : 'Лобби'}</h1>
      <small><Users size={15} /> {room.players.length} / 20</small>
    </div>
    {!room.local && <Invite {...props} />}
    <div className="al-columns">
      <section className="al-panel">
        <div className="al-row">
          <h2>Команды</h2>
          {host && <div className="al-step">{[2, 3, 4].map(count =>
            <button key={count} aria-pressed={count === room.teams} disabled={busy || count === room.teams}
              onClick={() => act('teams', { count })}>{count}</button>)}</div>}
        </div>
        {!room.local && <p>Гости без подключения играют с вашего телефона.</p>}
        {groups.map((players, t) => {
          const { Icon, title } = teams[t]
          return <div className="al-team" key={t} data-team={t}>
            <strong><Icon size={18} /> {title}</strong>
            {players.map(p => <Person key={p.id} player={p} {...props} />)}
            {!players.length && <small>Свободные места</small>}
          </div>
        })}
        {room.players.length < 20 && <form className="al-row" onSubmit={async e => {
          e.preventDefault()
          if (await act('add', { name: name.trim() })) setName('')
        }}>
          <input value={name} onChange={e => setName(e.target.value)} maxLength={28}
            placeholder={room.local ? 'Имя игрока' : 'Имя гостя'} aria-label="Добавить игрока" />
          <button className="al-alt" disabled={!name.trim() || busy}><Plus />Добавить</button>
        </form>}
        {host ? <>
          {!ready && <small>Нужно минимум по два игрока в каждой команде.</small>}
          <button className="al-main" disabled={!ready || busy || !allPacks[room.pack]} onClick={() => act('start')}>
            Начать игру <ArrowRight />
          </button>
        </> : <p>Когда все соберутся, ведущий начнёт игру.</p>}
      </section>
      <section className="al-stack al-picker">
        <div className="al-row"><h2>Категория</h2>
          <button onClick={() => open('Мои паки')}><Layers />{host ? 'Свой пак' : 'Предложить пак'}</button>
        </div>
        <Categories allPacks={allPacks} picked={room.pack} disabled={!host || busy} choose={id => act('pick', { id })} />
      </section>
    </div>
  </>
}
