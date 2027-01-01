import Dropdown from '../components/Dropdown'
import { useState } from 'react'
import { Check, ChevronDown, Drama, Plus, Shuffle, Sparkles, Timer, Trophy, UsersRound, X } from 'lucide-react'
import { useAuth } from '../context/useAuth'
import { api } from '../api/client'
import { useToast } from '../context/useToast'
import RoomInvite from '../party/RoomInvite'
import { familyThemes, buildDeck, defaults, maxLevelSize, splitGenerated } from './decks'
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
          {edit && r.teams > 1 && <Dropdown triggerClass="cr-select" ariaLabel="Сменить команду" disabled={busy} value={team}
            onChange={v => act('move', { id: p.id, team: v })}
            options={r.names.slice(0, r.teams).map((name, value) => ({ value, label: (value + 1) + ' · ' + name }))} />}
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

function Custom({ custom, update }) {
  const [count, setCount] = useState('45')
  const size = Number(count)
  const valid = Number.isInteger(size) && size >= 5 && size <= 500
  const [topic, setTopic] = useState('')
  const [pending, setPending] = useState(false)
  const toast = useToast()
  async function generate() {
    if (!valid || pending) return
    setPending(true)
    try {
      const { cards } = await api.post('/api/crocodile/theme', { topic, count: size })
      update(splitGenerated(cards))
    } catch (e) { toast.error(e.status ? e.message : 'Для генерации нужна сеть') }
    finally { setPending(false) }
  }
  return <div className="cr-stack">
    <input placeholder="Тема для ИИ, например офис" maxLength={100} value={topic} disabled={pending} onChange={e => setTopic(e.target.value)}/>
    <label className="cr-row">Количество заданий
      <input type="number" inputMode="numeric" min={5} max={500} step={1} value={count} disabled={pending}
        aria-invalid={!valid} style={{ maxWidth: 96 }} onChange={e => setCount(e.target.value)}/>
    </label>
    <div className="cr-choices">
      {[15, 45, 100, 300, 500].map(n => <button key={n} disabled={pending} aria-pressed={size === n}
        onClick={() => setCount(String(n))}>{n}</button>)}
    </div>
    {!valid && <small role="alert">Укажите целое число от 5 до 500.</small>}
    {custom.some(Boolean) && <small>Генерация заменит текущий набор на этом устройстве.</small>}
    <button className="cr-secondary" disabled={!valid || pending || !topic.trim()} onClick={generate}>
      <Sparkles/>{pending ? 'Сочиняю…' : 'Создать набор с ИИ'}
    </button>
    <small>По одному заданию в строке. Нужны все три уровня. Набор остаётся на этом устройстве.</small>
    {custom.map((group, i) => <label key={i}>
      <span className="cr-row">{['Лёгкие', 'Средние', 'Сложные'][i]}<b>{group.split('|').filter(w => w.trim()).length}</b></span>
      <textarea disabled={pending} maxLength={30500} value={group.replaceAll('|', '\n')}
        onChange={e => update(custom.map((v, j) => i === j ? e.target.value.replaceAll('\n', '|') : v))}/>
    </label>)}
  </div>
}

export default function Lobby(game) {
  const { room: r, act, host, invite, busy } = game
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
  const validCustom = custom.every(group => {
    const count = group.split('|').filter(w => w.trim()).length
    return count >= 1 && count <= 500
  })
  const valid = (!selected.includes('Свои') || validCustom) &&
    deck.every(group => group.length && group.length <= maxLevelSize && group.every(w => w.length <= 60))
  const allFamily = familyThemes.every(t => selected.includes(t))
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
        <details><summary>Темы и ИИ · {deck.flat().length}{selected.includes('18+') && ' · 18+'}<ChevronDown/></summary>
          <div className="cr-row">
            <button className="cr-text" onClick={() => pick([...(allFamily ? [] : familyThemes), ...selected.filter(t => t === 'Свои')])}>
              {allFamily ? 'Снять готовые' : 'Все без 18+'}
            </button>
            <small>По 300 в каждой теме</small>
          </div>
          <div className="cr-choices">{[...familyThemes, '18+', 'Свои'].map(title => <button key={title} aria-pressed={selected.includes(title)}
            onClick={() => pick(selected.includes(title) ? selected.filter(t => t !== title) : [...selected, title])}>
            {title === 'Свои' ? <><Sparkles size={16}/>Свои и ИИ</> : title}</button>)}</div>
          {selected.includes('Свои') && <Custom {...{ custom, update }}/>}
        </details>
      </section>
      <section>
        <div className="cr-row"><h3><Timer/>Время хода</h3>
          <Dropdown ariaLabel="Время хода" triggerClass="cr-select" value={options.seconds} onChange={v => change('seconds', v)}
            options={[30, 45, 60, 90, 120].map(value => ({ value, label: value + ' сек' }))} /></div>
        {r.mode !== 'coop' && <label className="cr-row"><h3><Trophy/>Цель</h3>
          <Dropdown triggerClass="cr-select" value={options.goal} onChange={v => change('goal', v)}
            options={[0, 5, 10, 15, 20, 30, 50, 100].map(value => ({ value, label: value ? value + ' очков' : 'По ходу каждому' }))} /></label>}
        <details><summary>Особые правила<ChevronDown/></summary>
          {Object.entries({ last: 'Последнее слово для всех', theatre: 'Безумный театр · +1 за условие', penalty: 'Штраф за пропуск' }).map(([k, text]) =>
            <button key={k} className="cr-switch" disabled={k === 'penalty' && r.mode === 'solo'}
              aria-pressed={options[k] || (k === 'penalty' && r.mode === 'solo')} onClick={() => change(k, !options[k])}>{text}<Check size={18}/></button>)}
        </details>
      </section>
      {!ready && <small>Нужно хотя бы два игрока {r.teams > 1 && 'в каждой команде'}.</small>}
      {!valid && <small>Выберите тему. Для своего набора нужно от 1 до 500 заданий на уровень, до 60 символов каждое.</small>}
      <button className="cr-primary" disabled={busy || !ready || !valid} onClick={() => act('start', { options, deck })}>Начать игру</button>
    </> : <small>Ведущий выбирает задания и время хода</small>}
  </div>
}
