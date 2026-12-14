import { useState } from 'react'
import {
  ArrowLeftRight, ArrowRight, Check, Copy, Crown, KeyRound, Layers, Pencil, Plus, Send, Shuffle, Smartphone, Users, X,
} from 'lucide-react'
import { useToast } from '../context/useToast'
import { useAuth } from '../context/useAuth'
import { Bubbles, Logo } from './Art'
import { Categories } from './Packs'
import { goalTitle, roomTeams } from './teams'

export function Home({ allPacks, act, busy, offline }) {
  const [selected, pick] = useState(['warmup'])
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
      <button className="al-main" disabled={busy || offline} onClick={() => act('create', { selected })}>
        <Users /><span>Создать комнату<small>Телефоны и гости</small></span><ArrowRight />
      </button>
      <button className="al-alt" disabled={busy} onClick={() => act('phone', { selected })}>
        <Smartphone /><span>Один телефон<small>Можно без сети</small></span><ArrowRight />
      </button>
      <form className="al-join" onSubmit={e => { e.preventDefault(); act('join', { code }) }}>
        <KeyRound size={18} />
        <input aria-label="Код комнаты" placeholder="Код комнаты" autoComplete="off" autoCapitalize="characters"
          value={code} onChange={e => setCode(e.target.value.toUpperCase().replace(/[^A-Z2-9]/g, '').slice(0, 6))} />
        <button disabled={busy || offline || code.length !== 6}>Войти<ArrowRight /></button>
      </form>
    </section>
    <Categories allPacks={allPacks} picked={selected} choose={pick} />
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
      <label className="al-move" title="Сменить команду">
        <ArrowLeftRight size={16} />
        <select aria-label={'Команда · ' + p.name} value={p.team} disabled={busy}
          onChange={e => act('move', { id: p.id, team: Number(e.target.value) })}>
          {roomTeams(room).map(({ title }, t) => <option value={t} key={t}>{title}</option>)}
        </select>
      </label>
      {host && p.offline && !guest && <button disabled={busy} aria-label={'Убрать ' + p.name}
        onClick={() => {
          if (window.confirm('Убрать игрока и его гостей из комнаты?')) act('dismiss', { id: p.id })
        }}><X /></button>}
      {(room.local || guest) && <button disabled={busy} aria-label={'Убрать ' + p.name}
        onClick={() => act('remove', { id: p.id })}><X /></button>}
    </>}
  </div>
}

function TeamName({ room, host, act, busy, team }) {
  const [draft, setDraft] = useState(null)
  const { Icon, title } = roomTeams(room)[team]
  const canEdit = host || room.players.some(p => p.id === room.me && p.team === team)
  const label = <strong><Icon size={18} />{title}</strong>
  if (!canEdit) return label
  if (draft === null) return <button className="al-team-title" aria-label={'Переименовать команду ' + title}
    onClick={() => setDraft(title)}>{label}<Pencil /></button>

  const name = draft.trim().replace(/\s+/g, ' ')
  const taken = room.names.slice(0, room.teams).some((n, i) => i !== team && n.toLowerCase() === name.toLowerCase())
  return <form onSubmit={async e => {
    e.preventDefault()
    if (name && !taken && await act('team_name', { name, team })) setDraft(null)
  }}>
    <div className="al-row">
      <input autoFocus aria-label="Название команды" maxLength={24} value={draft}
        onFocus={e => e.target.select()} onChange={e => setDraft(e.target.value)}
        onKeyDown={e => { if (e.key === 'Escape') setDraft(null) }} />
      <button aria-label="Сохранить название" disabled={!name || taken || busy}><Check /></button>
      <button type="button" aria-label="Отменить" onClick={() => setDraft(null)}><X /></button>
    </div>
    {taken && <small role="alert">Такое название уже занято.</small>}
  </form>
}

function Goal({ room, act, busy, host }) {
  const [custom, setCustom] = useState(null)
  const options = [...new Set([0, 10, 20, 30, 50, 100, room.goal || 0])].sort((a, b) => a - b)
  if (host && custom !== null) return <form className="al-row" onSubmit={async e => {
    e.preventDefault()
    if (await act('goal', { goal: Number(custom) })) setCustom(null)
  }}>
    <b>До</b>
    <input autoFocus aria-label="Цель в очках" type="number" inputMode="numeric" min="1" max="999"
      step="1" required value={custom} onChange={e => setCustom(e.target.value)} />
    <b>очков</b>
    <button aria-label="Сохранить цель" disabled={busy || !custom}><Check /></button>
    <button type="button" aria-label="Отменить" onClick={() => setCustom(null)}><X /></button>
  </form>
  return <div className="al-row al-goal">
    <strong>Партия</strong>
    {host ? <select aria-label="Длина партии" value={room.goal || 0} disabled={busy}
      onChange={e => e.target.value === 'custom' ? setCustom('') : act('goal', { goal: Number(e.target.value) })}>
      {options.map(n => <option key={n} value={n}>{goalTitle(n)}</option>)}
      <option value="custom">Своя цель…</option>
    </select> : <b>{goalTitle(room.goal)}</b>}
  </div>
}

export function Lobby(props) {
  const { room, host, act, busy, allPacks, open } = props
  const [name, setName] = useState('')
  const groups = roomTeams(room).map((_, i) => room.players.filter(p => p.team === i))
  const selected = room.selected.filter(id => allPacks[id])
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
        {host && <button className="al-alt" disabled={busy || room.players.length < room.teams}
          onClick={() => act('shuffle')}><Shuffle />Перемешать</button>}
        {groups.map((players, t) => {
          return <div className="al-team" key={t} data-team={t}>
            <TeamName {...props} team={t} />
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
        <Goal {...props} />
        {host ? <>
          {!ready && <small>Нужно минимум по два игрока в каждой команде.</small>}
          {!selected.length && <small>Нужна хотя бы одна категория.</small>}
          <button className="al-main" disabled={!ready || busy || !selected.length} onClick={() => act('start')}>
            Начать игру <ArrowRight />
          </button>
        </> : null}
      </section>
      <section className="al-stack al-picker">
        <Categories allPacks={allPacks} picked={selected} disabled={!host || busy}
          choose={ids => act('pick', { selected: ids })} action={
            <button onClick={() => open('Мои паки')}><Layers />{host ? 'Свой пак' : 'Предложить пак'}</button>
          } />
      </section>
    </div>
  </>
}
