import { useState } from 'react'
import { Check, ChevronDown, Drama, Plus, Shuffle, Sparkles, Timer, Trophy, UsersRound, X } from 'lucide-react'
import { useAuth } from '../context/useAuth'
import { api } from '../api/client'
import { useToast } from '../context/useToast'
import RoomInvite from '../party/RoomInvite'
import { decks, buildDeck, defaults } from './decks'
import Poster from './Poster'

const formats = { teams: 'Команды', solo: 'Один против всех', coop: 'Кооператив' }
const levels = { risk: 'Риск', mixed: 'Случайные', easy: 'Лёгкие', medium: 'Средние', hard: 'Сложные' }

function Name({ value, save, disabled, label, max = 28 }) {
  const [draft, setDraft] = useState(value)
  return <input disabled={disabled} aria-label={label} maxLength={max} value={draft}
    onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter') e.target.blur() }}
    onBlur={() => {
      if (draft.trim() && draft.trim() !== value) save(draft.trim())
      setDraft(value)
    }}/>
}

function People({ room: r, act, host, busy }) {
  const [name, setName] = useState('')
  return <>
    <div className="cr-row"><h3><UsersRound/>{r.players.length} из 20</h3>
      {host && r.teams > 1 && <button disabled={busy || r.players.length < r.teams} onClick={() => act('shuffle')}><Shuffle size={17}/>Перемешать</button>}
    </div>
    {r.names.slice(0, r.teams).map((title, team) => <div key={team} className="cr-group">
      {r.teams > 1 && <Name key={title} label="Название команды" value={title} disabled={!host} max={24}
        save={name => act('team_name', { name, team })}/>}
      {r.players.filter(p => p.team === team).map(p => {
        const edit = host || p.device === r.me
        return <div key={p.id} className="cr-row">
          <span className="cr-avatar">{Array.from(p.name)[0]}</span>
          <Name key={p.name} value={p.name} disabled={!edit} label="Имя игрока" save={name => act('rename', { id: p.id, name })}/>
          {edit && r.teams > 1 && <select aria-label="Сменить команду" disabled={busy} value={team}
            onChange={e => act('move', { id: p.id, team: Number(e.target.value) })}>
            {r.names.slice(0, r.teams).map((n, i) => <option value={i} key={i}>{i+1} · {n}</option>)}
          </select>}
          {edit && (r.local || p.id !== p.device) && <button disabled={busy} aria-label={'Убрать ' + p.name}
            onClick={() => act('remove', { id: p.id })}><X size={18}/></button>}
        </div>
      })}
    </div>)}
    {r.players.length < 20 && <form className="cr-row" onSubmit={async e => {
      e.preventDefault()
      if (await act('add', { name: name.trim() })) setName('')
    }}>
      <input placeholder="Имя игрока" value={name} onChange={e => setName(e.target.value)} maxLength={28}/>
      <button className="cr-secondary" disabled={!name.trim() || busy} aria-label="Добавить"><Plus/></button>
    </form>}
  </>
}

function Custom({ custom, update, preview }) {
  const [topic, setTopic] = useState('')
  const [pending, setPending] = useState(false)
  const toast = useToast()
  async function generate() {
    setPending(true)
    try {
      const { cards } = await api.post('/api/crocodile/theme', { topic, count: 45 })
      update([0, 15, 30].map(i => cards.slice(i, i + 15).join('|')))
    } catch (e) { toast.error(e.status ? e.message : 'Для генерации нужна сеть') }
    finally { setPending(false) }
  }
  return <div className="cr-stack">
    <input placeholder="Тема для ИИ, например офис" maxLength={100} value={topic} onChange={e => setTopic(e.target.value)}/>
    <button className="cr-secondary" disabled={preview || pending || !topic.trim()} onClick={generate}>
      <Sparkles/>{pending ? 'Сочиняю…' : 'Создать 45 заданий с ИИ'}
    </button>
    <small>По одному заданию в строке. Нужны все три уровня. Набор остаётся на этом устройстве.</small>
    {custom.map((group, i) => <textarea maxLength={30500} key={i} placeholder={['Лёгкие', 'Средние', 'Сложные'][i]}
      value={group.replaceAll('|', '\n')} onChange={e => update(custom.map((v, j) => i === j ? e.target.value.replaceAll('\n', '|') : v))}/>)}
  </div>
}

export default function Lobby(game) {
  const { room: r, act, host, invite, busy, preview } = game
  const [options, set] = useState(defaults)
  const [selected, pick] = useState(['Разминка', 'Звери'])
  const { userId } = useAuth()
  const key = 'crocodile:deck:' + userId
  const [custom, setCustom] = useState(() => {
    try {
      const saved = JSON.parse(localStorage.getItem(key))
      if (Array.isArray(saved) && saved.length === 3 && saved.every(v => typeof v === 'string')) return saved
    } catch { /* Optional inside WebViews. */ }
    return ['', '', '']
  })
  function update(value) {
    setCustom(value)
    try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* Still playable in memory. */ }
  }
  const deck = buildDeck(selected, custom)
  const valid = (!selected.includes('Свои') || custom.every(group => group.replaceAll('|', '').trim())) && deck.every(group => group.length && group.length <= 500 && group.every(w => w.length <= 60))
  const ready = Array.from({ length: r.teams }, (_, i) => r.players.filter(p => p.team === i).length).every(n => n >= 2)
  const change = (k, v) => set({ ...options, [k]: v })
  return <div className="cr-stack">
    <div className="cr-banner"><Poster compact/><h2>{r.local ? 'Один телефон' : 'Комната'}</h2></div>
    {!r.local && <RoomInvite game="crocodile" code={r.code} invite={invite} className="cr-row" codeClass="cr-code" buttonClass="cr-secondary"/>}
    <section>
      {host ? <div className="cr-choices">{Object.entries(formats).map(([mode, label]) =>
        <button key={mode} disabled={busy} aria-pressed={mode === r.mode}
          onClick={() => mode !== r.mode && act('format', { mode, count: mode === 'teams' ? Math.max(r.teams, 2) : 1 })}>{label}</button>)}</div> : <h3>{formats[r.mode]}</h3>}
      {host && r.teams > 1 && <div className="cr-row">Команд<div className="cr-choices">
        {[2,3,4,5,6].map(count => <button key={count} disabled={busy} aria-pressed={count === r.teams}
          onClick={() => count !== r.teams && act('format', { mode: 'teams', count })}>{count}</button>)}</div></div>}
      <details open={!ready || !host}><summary>Участники · {r.players.length}<ChevronDown/></summary>
        <div className="cr-stack"><People {...game}/></div>
      </details>
    </section>
    {host ? <>
      <section>
        <h3><Drama/>Задания</h3>
        <div className="cr-choices">{Object.entries(levels).map(([k, label]) => <button key={k}
          aria-pressed={options.level === k} onClick={() => change('level', k)}>{label}</button>)}</div>
        <small>{options.level === 'risk' ? 'Выбор из трёх · +1, +2 или +3' : 'Одна карточка · +1 за ответ'}</small>
        <details><summary>Темы и ИИ · {deck.flat().length}<ChevronDown/></summary>
          <div className="cr-choices">{[...Object.keys(decks), 'Свои'].map(title => <button key={title} aria-pressed={selected.includes(title)}
            onClick={() => pick(selected.includes(title) ? selected.filter(t => t !== title) : [...selected, title])}>
            {title === 'Свои' ? <><Sparkles size={16}/>Свои и ИИ</> : title}</button>)}</div>
          {selected.includes('Свои') && <Custom {...{ custom, update, preview }}/>}
        </details>
      </section>
      <section>
        <div className="cr-row"><h3><Timer/>Время хода</h3>
          <select value={options.seconds} onChange={e => change('seconds', Number(e.target.value))}>
            {[30,45,60,90,120].map(v => <option value={v} key={v}>{v} сек</option>)}</select></div>
        {r.mode !== 'coop' && <label className="cr-row"><h3><Trophy/>Цель</h3>
          <select value={options.goal} onChange={e => change('goal', Number(e.target.value))}>
            {[0,5,10,15,20,30,50,100].map(v => <option value={v} key={v}>{v ? v + ' очков' : 'По ходу каждому'}</option>)}</select></label>}
        <details><summary>Особые правила<ChevronDown/></summary>
          {Object.entries({ last: 'Последнее слово для всех', theatre: 'Безумный театр · +1 за условие', penalty: 'Штраф за пропуск' }).map(([k, text]) =>
            <button key={k} className="cr-switch" aria-pressed={options[k]} onClick={() => change(k, !options[k])}>{text}<Check size={18}/></button>)}
        </details>
      </section>
      {!ready && <small>Нужно хотя бы два игрока {r.teams > 1 && 'в каждой команде'}.</small>}
      {!valid && <small>Выберите тему. На каждый уровень нужно от 1 до 500 заданий длиной до 60 символов.</small>}
      <button className="cr-primary" disabled={busy || !ready || !valid} onClick={() => act('start', { options, deck })}>Начать игру</button>
    </> : <small>Ведущий выбирает задания и время хода</small>}
  </div>
}
