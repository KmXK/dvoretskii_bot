import { useEffect, useLayoutEffect, useState, useCallback, useRef } from 'react'
import { motion as Motion, AnimatePresence } from 'framer-motion'
import { useParams, useNavigate, Link } from 'react-router-dom'
import {
  ArrowLeft, Bell, BookOpen, ChartColumn, Check, ChevronDown, ChevronRight, Copy, CreditCard, Drama,
  Gamepad2, ListChecks, Mic, Plus, Search, Settings, Shield, SlidersHorizontal, Sparkles,
  Trash2, Users, Wallet, Wrench, X, Zap,
} from 'lucide-react'
import Loader from '../components/Loader'
import Dropdown from '../components/Dropdown'
import { api } from '../api/client'
import { guideLines, helpItems, matchesFeature } from './settings'

const icons = { base: BookOpen, games: Gamepad2, ai: Sparkles, media: Mic, tools: Wrench, plans: ListChecks, money: Wallet,
  stats: ChartColumn, fun: Gamepad2, people: Users, manage: Shield, system: Settings }
const colors = {
  ai: 'text-violet-400', media: 'text-sky-400', tools: 'text-amber-400', plans: 'text-teal-400',
  money: 'text-emerald-400', stats: 'text-blue-400', fun: 'text-pink-400', people: 'text-orange-400',
  manage: 'text-rose-400', games: 'text-pink-400',
}

function CommandExample({ command }) {
  const [status, setStatus] = useState('')
  const code = useRef(null)
  async function copy() {
    try {
      await navigator.clipboard.writeText(command)
      setStatus('Скопировано')
    } catch {
      const selection = window.getSelection()
      selection.selectAllChildren(code.current)
      setStatus(document.execCommand('copy') ? 'Скопировано' : 'Скопируйте выделенный текст')
    }
  }
  return <div>
    <div className="flex items-center gap-2">
      <code className="flex-1 min-w-0 text-gold select-all" ref={code}>{command}</code>
      <button className="p-2 text-spotify-text" aria-label={`Скопировать ${command}`} onClick={copy}>
        {status === 'Скопировано' ? <Check size={16} /> : <Copy size={16} />}
      </button>
    </div>
    <span role="status" className="text-xs text-spotify-text">{status}</span>
  </div>
}

function Guide({ pages }) {
  const lines = guideLines(pages)
  if (!lines.length) return null
  return <section className="space-y-2 py-4 text-sm break-words">
    <h3 className="font-bold flex items-center gap-2"><BookOpen size={16} className="text-gold" />Как пользоваться</h3>
    {lines.map((line, i) => {
      const [phrase, ...examples] = line.split(' → /')
      if (examples.length) return <div key={i} className="rounded-xl bg-spotify-dark p-3">
        <p className="text-spotify-text mb-1">{phrase}</p>
        <CommandExample command={'/' + examples.join(' → /')} />
      </div>
      if (!line.startsWith('/')) return <p key={i}>{line}</p>
      const [usage, ...notes] = line.split(' — ')
      return <div key={i} className="pt-2">
        <code className="text-gold">{usage}</code>
        <p className="text-spotify-text">{notes.join(' — ')}</p>
      </div>
    })}
  </section>
}

const panel = 'rounded-2xl bg-spotify-gray border border-white/5'
const action = 'px-3 py-2 text-sm font-medium rounded-xl bg-white/5 hover:bg-white/10 transition-colors disabled:opacity-50'
const field = 'rounded-xl bg-spotify-dark px-3 py-2 text-sm min-w-0 outline-none focus:ring-2 focus:ring-gold/60'

function Switch({ label, checked, disabled, onChange }) {
  return (
    <button role="switch" aria-label={label} aria-checked={checked} disabled={disabled}
      onClick={() => onChange(!checked)} className="shrink-0 p-2 disabled:opacity-60">
      <span className={`block rounded-full w-10 p-1 transition-colors ${checked ? 'bg-gold' : 'bg-spotify-light-gray'}`}>
        <span className={`block rounded-full size-4 transition-transform ${checked ? 'translate-x-4 bg-black' : 'bg-spotify-text'}`} />
      </span>
    </button>
  )
}

function NotificationsPanel() {
  const [prefs, setPrefs] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    api.get('/api/user/me/preferences').then(setPrefs).catch(e => setError(e.message))
  }, [])
  async function save(change) {
    setBusy(true)
    setError('')
    try { setPrefs(await api.patch('/api/user/me/preferences', change)) }
    catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  if (!prefs) return error || <Loader scale={0.6} />
  return (
    <div className={`${panel} p-4 space-y-3`}>
      <h2 className="font-bold">Личные уведомления</h2>
      <p className="text-sm text-spotify-text">Действуют во всех чатах.</p>
      {Object.entries({ fr_notifications_enabled: 'Статус моих предложений', bills_notifications_enabled: 'Платежи и счета' })
        .map(([key, title]) => <div key={key} className="flex items-center justify-between text-sm">
          {title}<Switch label={title} checked={prefs[key]} disabled={busy} onChange={v => save({ [key]: v })} />
        </div>)}
      <form className="border-t border-white/5 pt-4" onSubmit={e => {
        e.preventDefault()
        save({ quiet: new FormData(e.currentTarget).getAll('hour').map(Number) })
      }}>
        <h3 className="text-sm font-bold">Тихие часы для счетов</h3>
        <div className="flex flex-wrap gap-2 items-center mt-2">
          {prefs.quiet.map((h, i) => <label key={i} className="text-sm">{i ? 'до' : 'с'}{' '}
            <input className={`${field} w-16`} name="hour" type="number" min="0" max={i ? 24 : 23} defaultValue={h} required />
          </label>)}
          <button disabled={busy} className={action}>Сохранить</button>
        </div>
        <p className="mt-2 text-xs text-spotify-text">С 0 до 24 — без тихих часов.</p>
      </form>
      <Link to="/bills?details=1" className="flex gap-2 items-center text-gold text-sm py-2">
        <CreditCard size={17} /> Платёжные реквизиты <ChevronRight size={16} />
      </Link>
      {error && <p role="alert" className="text-red-400">{error}</p>}
    </div>
  )
}

function TabButton({ active, onClick, children }) {
  return <button aria-pressed={active} onClick={onClick}
    className={`px-3 py-2 rounded-xl text-sm font-medium inline-flex items-center gap-1.5 transition-colors ${active
      ? 'bg-gold-soft text-gold' : 'text-spotify-text hover:bg-white/5'}`}>{children}</button>
}

function SharedOption({ actions, disabled, change }) {
  const [op, setOp] = useState(Object.keys(actions)[0])
  return <form className="space-y-2 pb-3" onSubmit={async e => {
    e.preventDefault()
    const form = e.currentTarget
    if (await change({ action: op, text: new FormData(form).get('text') })) form.reset()
  }}>
    <Dropdown value={op} onChange={setOp} options={Object.entries(actions).map(([value, [label]]) => ({ value, label }))} />
    <label className="block text-spotify-text">{actions[op][1]}
      <input className={`${field} w-full mt-2`} key={op} required maxLength={2000} name="text" />
    </label>
    <button className={action} disabled={disabled}>Применить для всех чатов</button>
  </form>
}

function Option({ name, info, disabled, change, open, personal }) {
  if (info.kind === 'command') return (
    <details className="py-3">
      <summary className="cursor-pointer">{info.label}</summary>
      <p className="text-spotify-text whitespace-pre-wrap break-words py-2">{info.detail || 'Сначала включите функцию.'}</p>
      {Object.keys(info.actions || {}).length > 0 &&
        <SharedOption actions={info.actions} disabled={disabled} change={change} />}
    </details>
  )
  if (info.kind === 'personal' || info.kind === 'link') return (
    <button className="flex items-center gap-2 w-full text-left py-3"
      onClick={() => info.kind === 'personal' ? personal() : open(name)}>
      <span className="flex-1">{info.label}</span>
      <span className="text-xs text-spotify-text">{info.kind === 'personal' ? 'Личное' : info.value ? 'Вкл' : 'Выкл'}</span>
      <ChevronRight size={16} />
    </button>
  )
  if (info.kind === 'interval') return (
    <div className="py-4">
      <p>{info.label} · <span className="text-gold">{info.summary}</span></p>
      {!disabled && <>
        <div className="flex flex-wrap gap-1.5 mt-3">
          {[1, 3, 6, 12, 24, 48, 0].map(h => <button key={h} aria-pressed={info.value === h * 3600}
            className={`${action} aria-pressed:text-gold aria-pressed:ring-1 aria-pressed:ring-gold/60`}
            onClick={() => change(h * 3600)}>{h ? h + ' ч' : 'Выкл'}</button>)}
        </div>
        <form className="flex gap-2 mt-2" onSubmit={e => {
          e.preventDefault()
          change(Number(new FormData(e.currentTarget).get('minutes')) * 60)
        }}>
          <input required name="minutes" type="number" min="1" max="525600" aria-label="Интервал в минутах"
            className={`${field} flex-1`} placeholder="Минуты" />
          <button className={action}>Применить</button>
        </form>
      </>}
    </div>
  )
  return <div className="flex items-center justify-between py-2">
    <div>{info.label}<p className="text-xs text-spotify-text">{info.hint}</p></div>
    <Switch label={info.label} checked={info.value} disabled={disabled} onChange={change} />
  </div>
}

function FeaturesTab({ data, chatId, refresh, tab, personal }) {
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState('all')
  const [expanded, setExpanded] = useState('')
  const [stack, setStack] = useState([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirm, setConfirm] = useState(null)
  const help = tab === 'help'
  const auto = tab === 'auto'
  const system = tab === 'system'
  const disabled = !data.is_chat_admin || busy
  const items = help ? helpItems(data)
    : data.features.filter(i => system === (i.section === 'system') && (!auto || i.automatic))
  const sections = help ? { base: 'Основные команды', ...data.sections, games: 'Игры' } : data.sections
  const recent = data.help?.recent || {}
  const visible = items.filter(i => matchesFeature(i, search, filter === 'new' ? 'all' : filter, help)
    && (filter !== 'new' || recent[i.key]))
  if (filter === 'new') visible.sort((a, b) => recent[b.key].localeCompare(recent[a.key]))
  const detail = items.find(i => i.key === stack.at(-1)) || data.features.find(i => i.key === stack.at(-1))
  const configurable = detail && data.features.some(i => i.key === detail.key)
  const detailKey = detail?.key
  const listScroll = useRef(0)
  useLayoutEffect(() => {
    window.scrollTo(0, detailKey ? 0 : listScroll.current)
  }, [detailKey])
  const open = key => {
    if (!detail) listScroll.current = window.scrollY
    setConfirm(null)
    setStack(s => [...s, key])
  }
  const persist = async payload => {
    setBusy(true)
    setError('')
    try {
      await api.patch(`/api/chats/${chatId}/settings`, payload)
      await refresh()
      setConfirm(null)
      return true
    } catch (e) { setError(e.status === 403 ? 'Изменять настройки могут администраторы чата.' : e.message) }
    finally { setBusy(false) }
  }
  const toggle = (item, enabled) => {
    if (item.confirm && enabled) {
      if (item !== detail) open(item.key)
      setConfirm(item)
    } else persist({ change: { feature: item.key, enabled } })
  }
  const renderItem = item => item.path ? (
    <Link key={item.key} to={item.path} className="flex items-center justify-between p-4 gap-3 text-sm">
      {item.title}<ChevronRight size={16} className="text-spotify-text shrink-0" />
    </Link>
  ) : (
    <div key={item.key} className="flex items-center px-2">
      <button onClick={() => open(item.key)} className="flex items-center gap-2 flex-1 text-left p-2.5 min-w-0">
        <div className="flex-1">
          <div className="text-sm font-medium">{item.title}
            {Object.keys(item.options).length > 0 && <SlidersHorizontal size={13} className="inline ml-2 text-gold" />}
          </div>
          {help && !item.active && <span className="text-xs text-spotify-text">Выключено в чате</span>}
          <div className="text-xs text-spotify-text mt-1">
            {auto ? [item.running ? 'Включено' : 'Неактивно', item.summary].filter(Boolean).join(' · ')
              : item.command ? '/' + item.command : item.description}
          </div>
        </div>
        <ChevronRight size={16} className="text-spotify-text shrink-0" />
      </button>
      {!auto && !help && <Switch label={item.title} checked={item.active} disabled={disabled} onChange={v => toggle(item, v)} />}
    </div>
  )
  return <div className="space-y-3">
    {error && <p role="alert" className="text-red-400 text-sm">{error}</p>}
    {detail ? (
      <Motion.div key={detail.key} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className={`${panel} p-4`}>
        <button className="text-sm flex items-center gap-2 text-gold mb-4" onClick={() => {
          setConfirm(null); setStack(s => s.slice(0, -1))
        }}><ArrowLeft size={16} /> Назад</button>
        <div className="flex items-center justify-between gap-2">
          <h2 className="font-bold text-lg">{detail.title}</h2>
          {configurable && <Switch label={detail.title} checked={detail.active} disabled={disabled} onChange={v => toggle(detail, v)} />}
        </div>
        <p className="text-sm text-spotify-text my-2">{detail.description}</p>
        <div className="text-xs flex flex-wrap gap-2 mb-4 text-spotify-text">
          {detail.command && <code className="text-gold">/{detail.command}</code>}
          {configurable && <span>{detail.active ? 'Включено' : 'Выключено'} · {detail.access}</span>}
        </div>
        {confirm && <div className="rounded-xl bg-gold-soft p-3 mb-3 text-sm" role="alert">
          {detail.confirm}
          <div className="flex gap-2 mt-3">
            <button disabled={busy} className={`${action} text-gold`} onClick={() => persist({
              change: { feature: detail.key, enabled: true, confirmed: true },
            })}>Подтверждаю включение</button>
            <button disabled={busy} className={action} onClick={() => setConfirm(null)}>Отмена</button>
          </div>
        </div>}
        {detail.summary && !['joke', 'curse'].includes(detail.key) &&
          <p className="text-sm mb-3 text-spotify-text">{detail.summary}</p>}
        {!detail.active && Object.values(detail.options).some(o => ['switch', 'interval'].includes(o.kind)) &&
          <p className="text-sm mb-3 text-spotify-text">Сохранённые параметры начнут действовать после включения.</p>}
        <div className="text-sm divide-y divide-white/5 border-t border-white/5">
          {Object.entries(detail.options).map(([key, info]) =>
            <Option key={key} name={key} info={info} disabled={disabled} open={open} personal={personal}
              change={value => persist({ option: { feature: detail.key, key, value } })} />)}
          <Guide pages={detail.guide} />
        </div>
      </Motion.div>
    ) : <>
      {!auto && !system && <>
        <label className={`${panel} px-4 py-3 flex gap-2 items-center focus-within:ring-1 focus-within:ring-gold`}>
          <Search size={18} className="text-spotify-text" />
          <input type="search" value={search} onChange={e => setSearch(e.target.value)}
            placeholder={help ? 'Команда или пример' : 'Функция или команда'} aria-label="Найти функцию" className="flex-1 text-sm min-w-0 outline-none" />
          {search && <button aria-label="Очистить" onClick={() => setSearch('')}><X size={15} /></button>}
        </label>
        <div className="flex flex-wrap gap-1">
          {Object.entries(help
            ? { all: 'Все', on: 'Включены', ...(Object.keys(recent).length ? { new: 'Новое за месяц' } : {}) }
            : { all: 'Все', on: 'Вкл', off: 'Выкл', options: 'С настройками' })
            .map(([k, title]) => <TabButton key={k} active={k === filter} onClick={() => setFilter(k)}>{title}</TabButton>)}
        </div>
      </>}
      {!visible.length && <p className="text-sm text-spotify-text">Ничего не найдено</p>}
      {auto || system || search || filter !== 'all'
        ? <div className={`${panel} divide-y divide-white/5`}>{visible.map(renderItem)}</div>
        : <div className={`${panel} divide-y divide-white/5`}>{Object.entries(sections).map(([section, title]) => {
          const group = items.filter(i => i.section === section)
          if (!group.length) return null
          const Icon = icons[section] || Settings
          const isOpen = expanded === section
          const count = group.filter(i => i.active).length
          return <div key={section}>
            <button className="flex items-center gap-3 p-3 text-left w-full" aria-expanded={isOpen}
              onClick={() => setExpanded(isOpen ? '' : section)}>
              <span className={`grid place-items-center size-10 rounded-xl bg-current/10 ${colors[section] || 'text-gold'}`}><Icon size={20} /></span>
              <span className="flex-1 text-sm font-semibold min-w-0">{title}
                <span className="block truncate text-xs font-normal text-spotify-text mt-0.5">
                  {group.filter(i => i.command).slice(0, 3).map(i => '/' + i.command).join('  ·  ')}
                </span>
              </span>
              <span className="text-sm tabular-nums text-spotify-text">{help ? group.length : `${count}/${group.length}`}</span>
              <ChevronDown size={17} className={`transition-transform text-spotify-text ${isOpen ? 'rotate-180' : ''}`} />
            </button>
            {isOpen && <div className="border-t border-white/5 divide-y divide-white/5">
              {group.map(renderItem)}
              {!help && data.is_chat_admin && <div className="p-3">
                {group.some(i => i.confirm) && <p className="mb-2 text-xs text-spotify-text">Функции 18+ включаются отдельно.</p>}
                <div className="flex gap-2">{[true, false].map(enabled => <button key={String(enabled)} disabled={busy}
                  className={`${action} flex-1`} onClick={() => persist({ change: { section, enabled } })}>
                  {enabled ? 'Включить все' : 'Выключить все'}
                </button>)}</div>
              </div>}
            </div>}
          </div>
        })}</div>}
    </>}
    {system && !detail && <RolesTab />}
  </div>
}

function AdminsTab({ data, chatId, refresh }) {
  const [adding, setAdding] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const update = async (id, add) => {
    setBusy(true)
    setError('')
    const path = `/api/chats/${chatId}/admins`
    try {
      if (add) await api.post(path, { user_id: id })
      else await api.delete(path + '/' + id)
      await refresh()
      setAdding('')
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return <div className={`${panel} p-4 space-y-3`}>
    <h2 className="font-bold">Управляющие ботом</h2>
    <p className="text-sm text-spotify-text">Администраторы Telegram получают доступ автоматически. Управляющие также могут назначать других участников.</p>
    {data.chat_admins.map(uid => <div key={uid} className="flex items-center justify-between text-sm">
      {data.members.find(u => u.id === uid)?.name || uid}
      <button className={`${action} text-red-400`} disabled={busy} onClick={() => update(uid, false)}>Снять</button>
    </div>)}
    <Dropdown value={adding} onChange={setAdding} placeholder="Выберите участника"
      options={data.members.filter(u => !data.chat_admins.includes(u.id)).map(u => ({ value: u.id, label: u.name }))} />
    <button className={`${action} text-gold`} disabled={busy || !adding} onClick={() => update(adding, true)}>Назначить</button>
    {error && <p role="alert" className="text-red-400">{error}</p>}
  </div>
}

function RolesTab() {
  const [roles, setRoles] = useState([])
  const [perms, setPerms] = useState([])
  const [busy, setBusy] = useState(false)
  const [newName, setNewName] = useState('')
  const [openRole, setOpenRole] = useState(null)
  const [adding, setAdding] = useState({})
  const [err, setErr] = useState(null)

  const refresh = useCallback(async () => {
    try {
      const [r, p] = await Promise.all([
        api.get('/api/roles'),
        api.get('/api/permissions'),
      ])
      setRoles(r)
      setPerms(p)
      setErr(null)
    } catch (e) {
      setErr(e.message)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  const createRole = async () => {
    if (!newName.trim()) return
    setBusy(true)
    try {
      await api.post('/api/roles', { name: newName.trim() })
      setNewName('')
      await refresh()
    } finally { setBusy(false) }
  }

  const togglePerm = async (role, perm) => {
    const next = new Set(role.permissions)
    if (next.has(perm)) next.delete(perm)
    else next.add(perm)
    await api.patch(`/api/roles/${role.id}`, { permissions: [...next] })
    await refresh()
  }

  const deleteRole = async (id) => {
    if (!confirm('Удалить роль?')) return
    await api.delete(`/api/roles/${id}`)
    await refresh()
  }

  const addUser = async (roleId) => {
    const value = adding[roleId]
    const uid = parseInt(value, 10)
    if (!uid) return
    await api.post(`/api/roles/${roleId}/users`, { user_id: uid })
    setAdding(prev => ({ ...prev, [roleId]: '' }))
    await refresh()
  }

  const removeUser = async (roleId, uid) => {
    await api.delete(`/api/roles/${roleId}/users/${uid}`)
    await refresh()
  }

  if (err) {
    return (
      <div className="bg-red-500/10 border border-red-500/20 rounded-xl p-4 text-red-400 text-sm">
        {err}
      </div>
    )
  }

  return (
    <div className="space-y-3">
      <div className="bg-spotify-dark rounded-xl p-3 flex gap-2">
        <input
          value={newName}
          onChange={e => setNewName(e.target.value)}
          placeholder="Название новой роли"
          className="flex-1 bg-spotify-bg text-white text-sm rounded-lg px-3 py-2"
        />
        <button
          onClick={createRole}
          disabled={!newName.trim() || busy}
          className="px-3 py-2 bg-gold text-black rounded-lg text-sm font-medium disabled:opacity-50 hover:bg-gold-2 transition-colors"
        >
          Создать
        </button>
      </div>

      {roles.length === 0 && (
        <p className="text-spotify-text text-sm text-center py-8">Ролей пока нет</p>
      )}

      {roles.map(role => {
        const open = openRole === role.id
        return (
          <div key={role.id} className="bg-spotify-dark rounded-xl overflow-hidden">
            <div className="flex items-center px-4 py-3">
              <button
                onClick={() => setOpenRole(open ? null : role.id)}
                className="flex-1 text-left flex items-center gap-2"
              >
                <Drama size={18} className="text-indigo" />
                <span className="text-white font-medium">{role.name}</span>
                <span className="text-xs text-spotify-text">
                  {role.user_ids.length} чел · {role.permissions.length} прав
                </span>
              </button>
              <button
                onClick={() => deleteRole(role.id)}
                className="text-red-400 hover:text-red-300 ml-2"
              >
                <Trash2 size={15} />
              </button>
            </div>
            <AnimatePresence initial={false}>
              {open && (
                <Motion.div
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: 'auto', opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  className="border-t border-white/5 overflow-hidden"
                >
                  <div className="p-3 space-y-3">
                    <div>
                      <h4 className="text-xs uppercase tracking-wide text-spotify-text mb-2">
                        Permissions
                      </h4>
                      <div className="space-y-1">
                        {perms.map(p => {
                          const has = role.permissions.includes(p.slug)
                          return (
                            <label
                              key={p.slug}
                              className="flex items-center gap-2 text-sm cursor-pointer"
                            >
                              <input
                                type="checkbox"
                                checked={has}
                                onChange={() => togglePerm(role, p.slug)}
                              />
                              <span className="text-white">{p.slug}</span>
                              {p.used_by.length > 0 && (
                                <span className="text-xs text-spotify-text/70">
                                  {p.used_by[0].feature}
                                </span>
                              )}
                            </label>
                          )
                        })}
                      </div>
                    </div>

                    <div>
                      <h4 className="text-xs uppercase tracking-wide text-spotify-text mb-2">
                        Пользователи
                      </h4>
                      <div className="space-y-1">
                        {role.user_ids.map(uid => (
                          <div key={uid} className="flex items-center gap-2 text-sm">
                            <span className="text-white">id {uid}</span>
                            <button
                              onClick={() => removeUser(role.id, uid)}
                              className="ml-auto text-xs text-red-400 hover:text-red-300"
                            >
                              Удалить
                            </button>
                          </div>
                        ))}
                      </div>
                      <div className="flex gap-2 mt-2">
                        <input
                          value={adding[role.id] || ''}
                          onChange={e =>
                            setAdding(prev => ({ ...prev, [role.id]: e.target.value }))
                          }
                          placeholder="user_id"
                          className="flex-1 bg-spotify-bg text-white text-sm rounded-lg px-3 py-2"
                        />
                        <button
                          onClick={() => addUser(role.id)}
                          className="px-3 py-2 bg-gold text-black rounded-lg font-medium hover:bg-gold-2 transition-colors flex items-center"
                        >
                          <Plus size={16} />
                        </button>
                      </div>
                    </div>
                  </div>
                </Motion.div>
              )}
            </AnimatePresence>
          </div>
        )
      })}
    </div>
  )
}

export default function SettingsPage() {
  const { chatId: param } = useParams()
  const navigate = useNavigate()
  const [chats, setChats] = useState([])
  const [error, setError] = useState('')
  const chatId = Number(param) || chats[0]?.id
  useEffect(() => {
    api.get('/api/settings/chats').then(r => setChats(r.chats)).catch(e => setError(e.message))
  }, [])
  return (
    <Motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }}
      className="mx-auto max-w-3xl px-4 pt-6 pb-6 text-white space-y-4">
      <div className="flex items-center gap-3">
        <h1 className="text-xl min-[360px]:text-2xl font-bold tracking-tight">Настройки</h1>
        <Dropdown className="flex-1 min-w-0" ariaLabel="Чат" value={chatId}
          onChange={id => navigate('/settings/' + id, { replace: true })}
          options={chats.map(c => ({ value: c.id, label: c.name }))} placeholder="Выберите чат" />
      </div>
      {error && <p role="alert" className="text-red-400">{error}</p>}
      {chatId && <ChatSettings key={chatId} chatId={chatId} />}
    </Motion.div>
  )
}

function ChatSettings({ chatId }) {
  const [data, setData] = useState(null)
  const [tab, setTab] = useState(() => new URLSearchParams(location.search).has('personal') ? 'personal' : 'features')
  const [error, setError] = useState('')
  const requests = useRef(0)
  const refresh = useCallback(async () => {
    const current = ++requests.current
    const response = await api.get(`/api/chats/${chatId}/settings`)
    if (requests.current === current) setData(response)
  }, [chatId])
  useEffect(() => {
    Promise.resolve().then(refresh).catch(e => setError(e.message))
  }, [refresh])
  if (error) return <p role="alert" className="text-red-400">{error}</p>
  if (!data) return <Loader scale={0.7} />
  const items = data.features.filter(i => i.section !== 'system')
  const tabs = [
    ['features', 'Функции', SlidersHorizontal], ['help', 'Справка', BookOpen], ['auto', 'Авто', Zap], ['personal', 'Личные', Bell],
  ]
  if (chatId < 0 && data.is_chat_admin) tabs.push(['admins', 'Доступ', Users])
  if (data.is_global_admin) tabs.push(['system', 'Система', Shield])
  return <>
    <nav aria-label="Разделы настроек" className={`rounded-2xl bg-spotify-dark p-1 ${tabs.length > 5
      ? 'grid grid-cols-3 min-[400px]:flex' : 'flex'}`}>
      {tabs.map(([key, title, icon]) => {
        const Icon = icon
        return (
          <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}
            className={`flex-1 flex flex-col items-center gap-1 py-2 rounded-xl text-[10px] min-[370px]:text-[11px] sm:text-sm font-semibold transition-colors ${tab === key
              ? 'bg-gold-soft text-gold' : 'text-spotify-text hover:bg-white/5'}`}>
            <Icon size={19} />{title}
          </button>
        )
      })}
    </nav>
    {tab === 'features' && <div className="text-sm text-spotify-text flex flex-wrap gap-2 items-center">
      <Check size={16} className="text-spotify-green" /> Включено {items.filter(i => i.active).length} из {items.length} функций
      {!data.is_chat_admin && <span>· Изменять могут администраторы чата</span>}
    </div>}
    {tab === 'personal' ? <NotificationsPanel />
      : tab === 'admins' && data.is_chat_admin ? <AdminsTab data={data} chatId={chatId} refresh={refresh} />
        : <FeaturesTab key={tab} data={data} chatId={chatId} tab={tab} refresh={refresh} personal={() => setTab('personal')} />}
  </>
}
