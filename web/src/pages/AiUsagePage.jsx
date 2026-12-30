import { useEffect, useState } from 'react'
import { motion as Motion } from 'framer-motion'
import { RefreshCw, X } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { useAuth } from '../context/useAuth'
import { api } from '../api/client'
import Loader from '../components/Loader'
import { money, percent, timeline } from './aiUsage'

const dimensions = {
  model: 'Модели', actor: 'Пользователи', chat: 'Чаты', feature: 'Функции', operation: 'Типы запросов',
  provider: 'Провайдеры', slot: 'Ключи OpenAI', ttl: 'Срок кэша', outcome: 'Результаты',
}
const labels = {
  agent: 'Агент', text: 'Текст', search: 'Поиск', vision: 'Анализ фото', image: 'Создание фото',
  image_edit: 'Правка фото', transcribe: 'Расшифровка', schedule: 'По расписанию', system: 'Система',
  background: 'Фоновые задачи', ok: 'Успешно', error: 'Ошибка', unknown: 'Неизвестно',
  AiRouterHandler: 'Обращения', AiRelatedFeature: 'Продолжения диалога', AIFeature: '/ai',
}
const fields = { cost: 'Стоимость', tokens: 'Токены', cached: 'Из кэша', calls: 'Вызовы', errors: 'Ошибки' }
const num = n => n?.toLocaleString('ru', { maximumFractionDigits: 2 }) ?? '—'
const card = 'rounded-2xl border border-white/5 bg-spotify-gray p-4'
const select = 'bg-spotify-dark rounded-xl px-3 py-2 text-sm text-white max-w-full'
const heading = 'text-xs font-bold tracking-wider uppercase text-spotify-text'
const localTime = ts => new Date(ts * 1000).toLocaleString('ru', { timeZone: 'Europe/Minsk', dateStyle: 'short', timeStyle: 'short' })

function Chart({ data }) {
  const [field, setField] = useState('cost')
  return <section className={card}>
    <div className="flex items-center justify-between mb-4 gap-2">
      <h2 className="font-bold">{data.step === 3600 ? 'По часам' : 'По дням'}</h2>
      <select aria-label="Показатель" className={select} value={field} onChange={e => setField(e.target.value)}>
        {Object.entries(fields).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </div>
    <ResponsiveContainer width="100%" height={190}>
      <BarChart data={timeline(data)} margin={{ left: -8, right: 4 }}>
        <CartesianGrid vertical={false} stroke="var(--color-spotify-light-gray)" strokeDasharray="3 4" />
        <XAxis dataKey="label" tick={{ fontSize: 11, fill: 'var(--color-spotify-text)' }} minTickGap={16} axisLine={false} tickLine={false} />
        <YAxis width={65} tickFormatter={v => Intl.NumberFormat('ru', { notation: 'compact', maximumSignificantDigits: 3 }).format(v)}
          tick={{ fontSize: 11, fill: 'var(--color-spotify-text)' }} axisLine={false} tickLine={false} />
        <Tooltip cursor={{ fill: 'var(--color-gold-soft)' }} contentStyle={{ background: 'var(--color-spotify-dark)', border: 'none', borderRadius: 12 }}
          formatter={field === 'cost' ? money : num} />
        <Bar name={fields[field]} dataKey={field} fill="var(--color-gold)" radius={[4, 4, 0, 0]} maxBarSize={40} isAnimationActive={false} />
      </BarChart>
    </ResponsiveContainer>
  </section>
}

function Details({ data, dimension, setDimension, filter }) {
  const [sort, setSort] = useState('cost')
  const rows = [...data.groups[dimension]].sort((a, b) => (b[sort] ?? -1) - (a[sort] ?? -1))
  return <section className={card}>
    <div className="flex flex-wrap gap-2 justify-between items-center mb-3">
      <h2 className="font-bold">Разбивка</h2>
      <select aria-label="Группировка" className={select} value={dimension} onChange={e => setDimension(e.target.value)}>
        {Object.entries(dimensions).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
    </div>
    <p className="text-xs text-spotify-text mb-3">Нажми на строку, чтобы отфильтровать весь отчёт. Заголовки сортируют столбцы.</p>
    <div className="overflow-auto max-h-96">
      <table className="min-w-full text-right text-sm whitespace-nowrap">
        <thead className="text-spotify-text text-xs sticky top-0 bg-spotify-gray"><tr>
          <th className="text-left">{dimensions[dimension]}</th>
          {Object.entries({ ...fields, input: 'Вход', output: 'Выход', written: 'Запись', reasoning: 'Рассуждение',
            hits: 'Попадания', savings: 'Экономия', limited: '429', unpriced: 'Без цены' }).map(([k, v]) =>
            <th key={k} className="pl-4 py-2"><button onClick={() => setSort(k)} className={sort === k ? 'text-gold' : ''}>{v}{sort === k && ' ↓'}</button></th>)}
        </tr></thead>
        <tbody>{rows.map(r => <tr key={r.name} onClick={() => filter(dimension, r.name)} className="border-t border-white/5 cursor-pointer hover:bg-white/5">
          <td className="text-left py-2"><button className="text-left text-gold max-w-48 truncate block" title={r.name}>
            {r.title || labels[r.name] || r.name}</button>{r.title && <span className="block text-xs text-spotify-text">{r.name}</span>}</td>
          <td className="pl-4">{money(r.cost)}</td>
          {[r.tokens, r.cached, r.calls, r.errors, r.input, r.output, r.written, r.reasoning, r.hits].map((n, i) => <td key={i} className="pl-4">{num(n)}</td>)}
          <td className="pl-4">{money(r.savings)}</td><td className="pl-4">{num(r.limited)}</td><td className="pl-4">{num(r.unpriced)}</td>
        </tr>)}</tbody>
      </table>
    </div>
  </section>
}

function Summary({ t, children }) {
  const items = [
    ['Расходы', money(t.cost), 'С ценой ' + num(t.priced) + ' из ' + num(t.calls)],
    ['Токены', num(t.tokens), 'Вход + выход'],
    ['Из кэша', percent(t.cached, t.input), num(t.cached) + ' токенов'],
    ['Экономия', money(t.savings), 'С учётом записи'],
  ]
  return <>
    <div className="grid gap-2 grid-cols-2 md:grid-cols-4">
      {items.map(([name, value, note]) => <section key={name} className={card}>
        <h2 className={heading}>{name}</h2><p className="my-1 font-display font-bold text-xl break-words">{value}</p>
        <p className="text-xs text-spotify-text">{note}</p>
      </section>)}
    </div>
    {children}
    <section className={card}>
      <h2 className="font-bold mb-3">Использование</h2>
      <dl className="grid gap-x-5 gap-y-2 sm:grid-cols-2 text-sm">
        {Object.entries({
          'Вызовы API': num(t.calls), 'Среднее время': num(t.elapsed / t.calls) + ' с',
          'Вход': num(t.input), 'Выход': num(t.output),
          'Записано в кэш': num(t.written), 'В т. ч. рассуждение': num(t.reasoning),
          'Попадания в кэш': num(t.hits) + ' из ' + num(t.eligible), 'Доля попаданий': percent(t.hits, t.eligible),
          'Вызовы инструментов': num(t.tool_calls), 'Веб-поиски': num(t.searches),
          'Ошибки и прерывания': num(t.errors), 'В т. ч. лимит 429': num(t.limited),
          'Токены изображений на входе': num(t.image_input), 'Аудио, с': num(t.seconds),
          'Ответы без токенов': num(t.missing), 'Ответы без цены': num(t.unpriced),
        }).map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-spotify-text">{k}</dt><dd>{v}</dd></div>)}
      </dl>
      {t.detailed > 0 && <>
        <h2 className="font-bold mb-3 mt-4">Состав расходов GPT · {num(t.detailed)} выз.</h2>
        <dl className="grid gap-x-5 gap-y-2 sm:grid-cols-2 text-sm">
          {Object.entries({ 'Обычный вход': t.input_usd, 'Выход': t.output_usd, 'Чтение кэша': t.read_usd,
            'Запись кэша': t.write_usd, 'Веб-поиски': t.search_usd }).map(([k, v]) =>
            <div key={k} className="flex justify-between gap-2"><dt className="text-spotify-text">{k}</dt><dd>{money(v)}</dd></div>)}
        </dl>
      </>}
      <p className="text-xs text-spotify-text mt-4 leading-relaxed">Стоимость по тарифам OpenAI Standard и данным OpenRouter. Ответы без цены в сумму не входят. Доля попаданий учитывает вызовы с чтением или записью кэша. Вход уже включает кэш, выход включает рассуждение.</p>
    </section>
  </>
}

function Dashboard() {
  const [days, setDays] = useState(7)
  const [dimension, setDimension] = useState('model')
  const [filters, setFilters] = useState({})
  const [version, refresh] = useState(0)
  const query = new URLSearchParams({ days, ...filters }).toString()
  const [state, setState] = useState({})
  const current = state.query === query && state.version === version
  const filter = (key, value) => setFilters(prev => {
    const next = { ...prev }
    if (value) next[key] = value
    else delete next[key]
    return next
  })
  useEffect(() => {
    let active = true
    api.get('/api/admin/ai-usage?' + query)
      .then(data => { if (active) setState({ query, version, data }) })
      .catch(() => { if (active) setState({ query, version, error: true }) })
    return () => { active = false }
  }, [query, version])
  const data = state.data
  return <Motion.div initial={{ opacity: 0, y: 5 }} animate={{ opacity: 1, y: 0 }}
    className="px-4 py-6 mx-auto max-w-5xl min-w-0 space-y-4 text-white tabular-nums">
    <div className="flex items-center justify-between">
      <h1 className="font-bold text-2xl">Расходы на ИИ</h1>
      <button aria-label="Обновить" className="bg-white/5 p-3 rounded-xl hover:bg-white/10 transition-colors" onClick={() => refresh(n => n + 1)}><RefreshCw size={17} /></button>
    </div>
    <div className="flex flex-wrap gap-1">{[1, 7, 30, 90, 180].map(n => <button key={n} aria-pressed={days === n}
      onClick={() => setDays(n)} className={'text-xs sm:text-sm px-2 sm:px-3 py-2 rounded-xl transition-colors ' + (n === days ? 'bg-gold-soft text-gold' : 'text-spotify-text hover:bg-white/5')}>
      {n === 1 ? 'Сегодня' : n + ' дн.'}</button>)}</div>
    {Object.keys(filters).length > 0 && <div className="flex flex-wrap gap-2">{Object.entries(filters).map(([k, v]) =>
      <button key={k} className="text-sm break-all bg-gold-soft text-gold px-3 py-2 rounded-xl" onClick={() => filter(k)}>
        {dimensions[k]} · {v} <X size={14} className="inline" /></button>)}<button className="text-xs" onClick={() => setFilters({})}>Сбросить</button></div>}
    {!current ? <Loader label="Считаю расходы…" /> : state.error ? <p role="alert">Не удалось загрузить отчёт. Попробуй обновить.</p>
      : !data.totals ? <p className={card}>За выбранный период и с этими фильтрами вызовов нет.</p> : <>
        <Summary t={data.totals}>
          <Chart data={data} />
          <Details data={data} dimension={dimension} setDimension={setDimension} filter={filter} />
        </Summary>
        <p className="text-xs text-spotify-text">Время Минска · первый вызов в выборке {localTime(data.totals.first)} · обновлено {localTime(data.end)}</p>
      </>}
  </Motion.div>
}

export default function AiUsagePage() {
  const { isAdmin } = useAuth()
  return isAdmin ? <Dashboard /> : <p className="p-4 text-spotify-text">Доступно только администраторам бота.</p>
}
