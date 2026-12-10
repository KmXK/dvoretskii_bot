import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { ArrowDown, Pause, Play, RefreshCw, Search, Terminal } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'

const POLL_DELAY = 4000
const buttonClass = 'inline-flex min-h-10 items-center justify-center gap-2 rounded-lg border border-white/10 bg-white/5 px-3 text-xs font-semibold text-white hover:bg-white/10 focus-visible:outline-2 focus-visible:outline-gold'

function LogViewer() {
  const [logText, setLogText] = useState(null)
  const [error, setError] = useState('')
  const [paused, setPaused] = useState(false)
  const [revision, refresh] = useState(0)
  const [query, setQuery] = useState('')
  const viewport = useRef(null)
  const following = useRef(true)
  const lastRevision = useRef(null)

  useEffect(() => {
    let active = true
    let controller
    let timer
    async function load() {
      controller = new AbortController()
      const deadline = window.setTimeout(() => controller.abort(), 10000)
      try {
        const response = await api.raw('/api/admin/logs?limit=500', {
          cache: 'no-store', signal: controller.signal,
        })
        if (!active) return
        if (response.status === 401 || response.status === 403) {
          setLogText(null)
          setError(response.status === 401 ? 'Войди через Telegram.' : 'Доступ к журналу отозван.')
          return
        }
        if (response.ok && response.headers.get('Content-Type')?.startsWith('text/plain')) {
          const text = await response.text()
          if (!active) return
          setLogText(text)
          setError('')
        } else setError('Журнал временно недоступен.')
      } catch {
        if (active) setError(controller.signal.aborted
          ? 'Сервер долго не отвечает.'
          : 'Не удалось обновить журнал.')
      } finally {
        window.clearTimeout(deadline)
      }
      if (!paused && active) {
        timer = window.setTimeout(poll, POLL_DELAY)
      }
    }
    function poll() {
      if (document.hidden) timer = window.setTimeout(poll, POLL_DELAY)
      else void load()
    }
    if (!paused || lastRevision.current !== revision) void load()
    lastRevision.current = revision
    return () => {
      active = false
      controller?.abort()
      window.clearTimeout(timer)
    }
  }, [paused, revision])

  const lines = logText === '' ? [] : logText?.replace(/\r?\n$/, '').split(/\r?\n/) ?? null
  const match = query.trim().toLowerCase()
  const visible = lines?.filter(line => !match || line.toLowerCase().includes(match))
  useLayoutEffect(() => {
    if (following.current && viewport.current) {
      viewport.current.scrollTop = viewport.current.scrollHeight
    }
  }, [logText, query])

  function scrollToLatest() {
    following.current = true
    if (viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight
  }

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <label className="flex min-h-10 min-w-44 flex-1 basis-full items-center gap-2 rounded-lg border border-white/10 bg-spotify-gray px-3 text-spotify-text focus-within:border-gold/60 sm:basis-auto">
          <Search size={16} aria-hidden="true" />
          <input
            className="w-full bg-transparent text-sm text-white outline-none placeholder:text-spotify-text"
            aria-label="Поиск по журналу"
            placeholder="Найти в журнале"
            value={query}
            onChange={event => setQuery(event.target.value)}
          />
        </label>
        <button type="button" className={buttonClass} onClick={() => setPaused(value => !value)}>
          {paused ? <Play size={15} /> : <Pause size={15} />}
          {paused ? 'Продолжить' : 'Пауза'}
        </button>
        <button type="button" className={buttonClass} onClick={() => refresh(value => value + 1)}>
          <RefreshCw size={15} /> Обновить
        </button>
      </div>
      {error && <p role="status" className="mb-3 rounded-lg bg-red-500/10 px-3 py-2 text-sm text-red-400">{error}</p>}
      <div className="overflow-hidden rounded-xl border border-white/10 bg-spotify-dark">
        <div className="flex min-h-12 items-center justify-between gap-2 border-b border-white/10 px-3 py-1.5">
          <span className="text-xs text-spotify-text">
            {lines === null ? '' : match ? `Найдено: ${visible.length} из ${lines.length}` : `Строк: ${lines.length}`}
          </span>
          <button type="button" className={buttonClass} onClick={scrollToLatest}>
            <ArrowDown size={15} /> К концу
          </button>
        </div>
        <pre
          ref={viewport}
          tabIndex={0}
          aria-label="Логи контейнера bot"
          className="h-[55dvh] min-h-56 overflow-auto overscroll-contain whitespace-pre-wrap p-3 font-mono text-xs leading-relaxed text-white [overflow-wrap:anywhere]"
          onScroll={event => {
            const node = event.currentTarget
            following.current = node.scrollHeight - node.clientHeight - node.scrollTop < 32
          }}
        >
          {visible?.length ? visible.map((line, index) => (
            <span key={index} className={
              /\b(?:ERROR|CRITICAL|FATAL)\b/.test(line) ? 'text-red-400'
                : /\b(?:WARNING|WARN)\b/.test(line) ? 'text-amber-400' : undefined
            }>{line}{'\n'}</span>
          )) : <span className="text-spotify-text">{
            lines === null ? (error ? 'Журнал недоступен.' : 'Загружаю журнал…')
              : match ? 'Совпадений нет.' : 'Логи пока не появились.'
          }</span>}
        </pre>
      </div>
    </>
  )
}

export default function BotLogsPage() {
  const { isAdmin } = useAuth()
  return (
    <section className="mx-auto max-w-6xl px-4 pb-6 pt-6">
      <h1 className="mb-4 flex items-center gap-2 text-2xl font-bold text-white">
        <Terminal aria-hidden="true" className="text-gold" size={23} /> Логи бота
      </h1>
      {isAdmin ? <LogViewer /> : <p className="text-sm text-spotify-text">Доступно только администраторам бота.</p>}
    </section>
  )
}
