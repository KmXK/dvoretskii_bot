import { useEffect, useRef, useState } from 'react'
import { Check, ChevronRight, Minus, Plus, Search, X } from 'lucide-react'
import './picker.css'

const modes = { symbol: 'Монета', lines: 'Линии', quote: 'Валюта' }
const placeholders = { symbol: 'Тикер или название монеты', lines: 'Найти монету для сравнения', quote: 'Найти валюту котировки' }
const aliases = { BTC: 'биткоин биткойн', ETH: 'эфир эфириум', SOL: 'солана', USDT: 'тезер доллар', USDC: 'доллар', EUR: 'евро', GRAM: 'ton тон грам', ADA: 'кардано' }
const common = ['BTC', 'ETH', 'SOL', 'BNB', 'XRP', 'USDT', 'USDC', 'EUR']

export default function CryptoPicker({ initialMode, load, apply, close }) {
  const [mode, setMode] = useState(initialMode)
  const [query, setQuery] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState('')
  const [limit, setLimit] = useState(30)
  const [retry, setRetry] = useState(0)
  const input = useRef(null)
  useEffect(() => {
    let active = true
    load().then(result => { if (active) setData(result) })
      .catch(e => { if (active) setError(e.message) })
    return () => { active = false }
  }, [load, retry])

  const { choice, pairs, names } = data || {}
  const selected = choice ? (mode === 'lines' ? choice.comparisons : [choice[mode]]) : []
  // Keep the selected comparison lines tradable when choosing another market.
  const allowedQuotes = base => (pairs[base] || []).filter(q =>
    choice.comparisons.every(other => other === base || pairs[other]?.includes(q)))
  const quoteFor = base => {
    const quotes = allowedQuotes(base)
    return [choice.quote, 'USDT'].find(q => quotes.includes(q)) || quotes[0]
  }
  let options = []
  if (choice) {
    if (mode === 'quote') options = allowedQuotes(choice.symbol)
    if (mode === 'symbol') options = Object.keys(pairs).filter(quoteFor)
    if (mode === 'lines') options = [...new Set([...selected, ...Object.keys(pairs)
      .filter(s => s !== choice.symbol && pairs[s].includes(choice.quote))])]
  }
  const term = query.trim().toLowerCase()
  function rank(s) {
    if (term && s.toLowerCase() === term) return -5
    if (term && s.toLowerCase().startsWith(term)) return -4
    if (selected.includes(s)) return -3
    return common.includes(s) ? common.indexOf(s) : common.length
  }
  const hits = options.filter(s => [s, names[s], aliases[s]].join(' ').toLowerCase().includes(term))
    .sort((a, b) => rank(a) - rank(b) || a.localeCompare(b))
  function switchMode(next) {
    setMode(next); setQuery(''); setLimit(30); setNotice(''); setError('')
    input.current?.focus()
  }
  async function choose(asset) {
    if (busy) return
    let field = mode === 'lines' ? (selected.includes(asset) ? 'remove' : 'add') : mode
    let value = asset
    if (mode === 'symbol' && quoteFor(asset) !== choice.quote) {
      field = 'pair'
      value = asset + '/' + quoteFor(asset)
    }
    setBusy(true); setError(''); setNotice('')
    try {
      const result = await apply(field, value)
      setData(prev => ({ ...prev, choice: result.choice }))
      setNotice('График обновлён')
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }
  return <section className="crypto-picker" aria-label="Поиск для графика">
    <header><div><small>Binance Spot</small><h1>{choice ? choice.symbol + ' / ' + choice.quote : 'Поиск рынка'}</h1></div>
      <button className="crypto-done" onClick={close} disabled={busy}>Готово</button></header>
    <div className="crypto-tabs" aria-label="Что выбрать">{Object.entries(modes).map(([k, label]) =>
      <button key={k} aria-pressed={mode === k} disabled={busy} onClick={() => switchMode(k)}>{label}</button>)}</div>
    <label className="crypto-input"><Search size={20}/><input ref={input} autoFocus type="search" value={query} aria-label={placeholders[mode]}
      placeholder={placeholders[mode]} onChange={e => { setQuery(e.target.value); setLimit(30) }}/>
      {query && <button aria-label="Очистить поиск" onClick={() => { setQuery(''); input.current?.focus() }}><X size={16}/></button>}</label>
    <div className="crypto-summary"><span>{data ? (mode === 'quote' ? 'Общие валюты выбранных монет' : mode === 'symbol' ? 'Доступные рынки' : 'Монеты в паре с ' + choice.quote) : 'Загружаем рынки…'}</span>
      {data && <b>{hits.length}</b>}</div>
    {error && <div role="alert" className="crypto-error">{error} {!data && <button onClick={() => { setError(''); setRetry(retry + 1) }}>Повторить</button>}</div>}
    <div role="status" className="crypto-status">{busy ? 'Обновляем график…' : notice}</div>
    {data && !hits.length && <p>Совпадений нет. Попробуйте другой тикер или название.</p>}
    <div className="crypto-results">{hits.slice(0, limit).map(s => {
      const on = selected.includes(s)
      const Icon = mode === 'lines' ? (on ? Minus : Plus) : (on ? Check : ChevronRight)
      return <button key={s} onClick={() => choose(s)} aria-pressed={on}
        disabled={busy || (mode === 'lines' && !on && selected.length >= 6)}>
        <span className="crypto-symbol">{s}</span><span className="crypto-name">{names[s] || s}{mode === 'symbol' && quoteFor(s) !== choice.quote && <small> · {s}/{quoteFor(s)}</small>}</span><Icon size={17}/></button>
    })}</div>
    {mode === 'lines' && selected.length >= 6 && <p>Выбраны все шесть линий сравнения.</p>}
    {hits.length > limit && <button className="crypto-more" onClick={() => setLimit(limit + 50)}>Показать ещё</button>}
  </section>
}
