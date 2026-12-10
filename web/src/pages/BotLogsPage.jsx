import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { ArrowDown, ChevronRight, Pause, Play, RefreshCw, Search, Terminal } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import { prepareEvents, visibleEvents } from '../log-viewer/events'

const POLL_DELAY = 4000
const timeFormat = new Intl.DateTimeFormat('ru', {
  timeZone: 'Europe/Minsk', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
const fullTimeFormat = new Intl.DateTimeFormat('ru', {
  timeZone: 'Europe/Minsk', dateStyle: 'medium', timeStyle: 'medium',
})
const levelStyles = {
  error: ['ERROR', 'bg-rose-500/15 text-rose-400'],
  warn: ['WARN', 'bg-amber-500/15 text-amber-400'],
  info: ['INFO', 'bg-sky-500/15 text-sky-400'],
  debug: ['DEBUG', 'bg-indigo-500/15 text-indigo-300'],
  other: ['LOG', 'bg-white/5 text-spotify-text'],
}
const sourceStyles = {
  bot: 'bg-gold',
  'telegram-api': 'bg-sky-400',
  caddy: 'bg-emerald-400',
  victoriametrics: 'bg-violet-400',
  flaresolverr: 'bg-orange-400',
  'fuck-renderer': 'bg-rose-400',
}
const buttonClass = 'inline-flex min-h-9 shrink-0 items-center justify-center gap-2 rounded-lg border border-white/10 bg-white/5 px-3 text-xs font-semibold text-white hover:bg-white/10 focus-visible:outline-2 focus-visible:outline-gold'
const columns = 'sm:grid sm:grid-cols-[5.2rem_4.4rem_8.1rem_minmax(0,1fr)_1rem] sm:items-center sm:gap-3'

function useJournal(container, paused, revision) {
  const [snapshot, setSnapshot] = useState(null)
  const [status, setStatus] = useState({ error: '', updated: null })
  const lastRequest = useRef(null)

  useEffect(() => {
    let active = true
    let controller
    let timer
    async function load() {
      controller = new AbortController()
      const deadline = window.setTimeout(() => controller.abort(), 10000)
      try {
        const response = await api.raw(`/api/admin/logs?format=json&container=${encodeURIComponent(container)}`, {
          cache: 'no-store', signal: controller.signal,
        })
        if (!active) return
        if (response.status === 401 || response.status === 403) {
          setSnapshot(null)
          setStatus({ error: response.status === 401 ? 'Войди через Telegram.' : 'Доступ к журналу отозван.', updated: null })
          return
        }
        if (!response.ok) throw new Error('Journal unavailable')
        const data = await response.json()
        if (!active) return
        setSnapshot({ ...data, container })
        setStatus({ error: '', updated: Date.now() })
      } catch {
        if (active) setStatus(previous => ({
          ...previous, error: controller.signal.aborted ? 'Сервер долго отвечает.' : 'Не удалось обновить журнал.',
        }))
      } finally {
        window.clearTimeout(deadline)
      }
      if (!paused && active) timer = window.setTimeout(poll, POLL_DELAY)
    }

    function poll() {
      if (document.hidden) timer = window.setTimeout(poll, POLL_DELAY)
      else void load()
    }

    const request = `${container}:${revision}`
    if (!paused || lastRequest.current !== request) void load()
    lastRequest.current = request
    return () => {
      active = false
      controller?.abort()
      window.clearTimeout(timer)
    }
  }, [container, paused, revision])

  return { snapshot, status }
}

function Source({ container }) {
  return (
    <span className="inline-flex min-w-0 items-center gap-1.5 whitespace-nowrap text-xs font-medium text-spotify-text">
      <span className={`size-1.5 shrink-0 rounded-full ${sourceStyles[container] || 'bg-spotify-text'}`} />
      <span className="truncate">{container}</span>
    </span>
  )
}

function LogRow({ event, onExpand }) {
  const date = new Date(event.timestamp)
  const validDate = !Number.isNaN(date.getTime())
  const [level, color] = levelStyles[event.level]

  return (
    <details onToggle={event => { if (event.currentTarget.open) onExpand() }}
      className="group border-b border-white/5 last:border-0 open:bg-white/[0.035]">
      <summary className={`grid cursor-pointer list-none grid-cols-[auto_auto_minmax(0,1fr)_1rem] items-center gap-x-2 gap-y-1 px-3 py-2.5 hover:bg-white/[0.045] focus-visible:outline-2 focus-visible:outline-gold [&::-webkit-details-marker]:hidden sm:px-4 ${columns}`}>
        <time title={validDate ? fullTimeFormat.format(date) : undefined} dateTime={event.timestamp}
          className="font-mono text-xs tabular-nums text-spotify-text">
          {validDate ? timeFormat.format(date) : '—'}
        </time>
        <span className={`w-fit rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${color}`}>{level}</span>
        <Source container={event.container} />
        <span className="col-span-4 row-start-2 min-w-0 truncate font-mono text-xs leading-5 text-white sm:col-span-1 sm:row-auto">
          {event.source && <span className="mr-2 text-spotify-text">{event.source}</span>}
          {event.summary}
        </span>
        <ChevronRight className="col-start-4 row-start-1 justify-self-end text-spotify-text transition-transform group-open:rotate-90 sm:col-start-auto sm:row-auto" size={15} aria-hidden="true" />
      </summary>
      <pre className="mx-3 mb-3 max-h-80 overflow-auto rounded-lg border border-white/5 bg-spotify-black/60 p-3 whitespace-pre-wrap font-mono text-xs leading-5 text-spotify-text [overflow-wrap:anywhere] sm:mx-4">
        {event.detail}
      </pre>
    </details>
  )
}

function LogViewer() {
  const [container, setContainer] = useState('all')
  const [level, setLevel] = useState('all')
  const [query, setQuery] = useState('')
  const [hideNoise, setHideNoise] = useState(true)
  const [paused, setPaused] = useState(false)
  const [revision, refresh] = useState(0)
  const viewport = useRef(null)
  const following = useRef(true)
  const { snapshot, status } = useJournal(container, paused, revision)

  const current = snapshot?.container === container ? snapshot.events : null
  const events = useMemo(() => prepareEvents(current ?? []), [current])
  const visible = useMemo(() => visibleEvents(events, { level, query, hideNoise }), [events, level, query, hideNoise])

  useLayoutEffect(() => {
    if (following.current && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }, [visible])

  function scrollToLatest() {
    following.current = true
    if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }

  return (
    <>
      <div className="mb-3 grid grid-cols-2 gap-2 md:flex md:flex-wrap">
        <label className="col-span-2 flex min-h-10 min-w-44 flex-1 items-center gap-2 rounded-lg border border-white/10 bg-spotify-gray px-3 text-spotify-text focus-within:border-gold/60">
          <Search size={16} aria-hidden="true" />
          <input className="w-full bg-transparent text-sm text-white outline-none placeholder:text-spotify-text"
            aria-label="Поиск по журналу" placeholder="Поиск по сообщениям" value={query} onChange={event => setQuery(event.target.value)} />
        </label>
        <select aria-label="Контейнер" value={container} onChange={event => { following.current = true; setContainer(event.target.value) }}
          className="min-h-10 max-sm:flex-1 rounded-lg border border-white/10 bg-spotify-gray px-2.5 text-xs font-medium text-white">
          <option value="all">Все контейнеры</option>
          {snapshot?.containers.map(name => <option key={name}>{name}</option>)}
        </select>
        <select aria-label="Уровень" value={level} onChange={event => setLevel(event.target.value)}
          className="min-h-10 max-sm:flex-1 rounded-lg border border-white/10 bg-spotify-gray px-2.5 text-xs font-medium text-white">
          <option value="all">Все уровни</option>
          {Object.entries(levelStyles).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}
        </select>
        <button type="button" className={buttonClass} onClick={() => setPaused(value => !value)}>
          {paused ? <Play size={14} /> : <Pause size={14} />}
          {paused ? 'Продолжить' : 'Пауза'}
        </button>
        <button type="button" className={buttonClass} onClick={() => refresh(value => value + 1)}>
          <RefreshCw size={14} /> Обновить
        </button>
      </div>
      {status.error && <p role="status" className="mb-3 rounded-lg bg-rose-500/10 px-3 py-2 text-sm text-rose-400">{status.error}</p>}
      <div className="overflow-hidden rounded-xl border border-white/10 bg-spotify-dark">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-3 py-2 sm:px-4">
          <div className="flex items-center gap-2 text-xs text-spotify-text">
            <span className={`size-2 rounded-full ${status.error ? 'bg-rose-400' : paused ? 'bg-amber-400' : 'bg-emerald-400'}`} />
            <span>{paused ? 'Пауза' : 'Автообновление'}</span>
            {status.updated && <span className="tabular-nums">· {timeFormat.format(status.updated)}</span>}
          </div>
          <label className="flex cursor-pointer items-center gap-2 text-xs text-spotify-text">
            <input type="checkbox" className="accent-gold" checked={hideNoise} onChange={event => setHideNoise(event.target.checked)} />
            Скрыть служебные
          </label>
        </div>
        <div className={`hidden border-b border-white/5 bg-white/[0.025] px-4 py-2 text-[10px] font-semibold uppercase tracking-wide text-spotify-text ${columns}`}>
          <span>Время · Минск</span><span>Уровень</span><span>Контейнер</span><span>Сообщение</span>
        </div>
        <div ref={viewport} tabIndex={0} aria-label="Журнал контейнеров"
          className="h-[56dvh] min-h-56 overflow-y-auto overscroll-contain focus-visible:outline-2 focus-visible:outline-gold"
          onScroll={event => {
            const node = event.currentTarget
            following.current = node.scrollHeight - node.clientHeight - node.scrollTop < 32
          }}
        >
          {visible.length ? visible.map(event => <LogRow key={event.id} event={event} onExpand={() => { following.current = false }} />) : (
            <p className="px-4 py-10 text-center text-sm text-spotify-text">{
              current === null ? (status.error ? 'Журнал недоступен.' : 'Загружаю журнал…')
                : events.length ? 'По текущим фильтрам событий нет.' : 'Логи пока не появились.'
            }</p>
          )}
        </div>
        <div className="flex items-center justify-between gap-2 border-t border-white/10 px-3 py-2 sm:px-4">
          <span className="text-xs tabular-nums text-spotify-text">
            {current !== null && `Событий: ${visible.length} из ${events.length}`}
          </span>
          <button type="button" className={buttonClass} onClick={scrollToLatest}><ArrowDown size={14} /> К концу</button>
        </div>
      </div>
    </>
  )
}

export default function BotLogsPage() {
  const { isAdmin } = useAuth()
  return (
    <section className="mx-auto max-w-6xl px-4 pb-6 pt-6">
      <h1 className="mb-4 flex items-center gap-2 text-2xl font-bold text-white">
        <Terminal aria-hidden="true" className="text-gold" size={23} /> Логи контейнеров
      </h1>
      {isAdmin ? <LogViewer /> : <p className="text-sm text-spotify-text">Доступно только администраторам бота.</p>}
    </section>
  )
}
