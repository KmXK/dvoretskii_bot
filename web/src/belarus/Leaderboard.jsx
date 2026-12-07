import { useEffect, useState } from 'react'
import { Trophy } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'

export default function Leaderboard({ gameDate, completed }) {
  const { userId } = useAuth()
  const [chats, setChats] = useState([])
  const [chat, setChat] = useState('')
  const [period, setPeriod] = useState('day')
  const [board, setBoard] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let active = true
    api.get('/api/user/' + userId + '/chats').then(({ chats }) => {
      if (!active) return
      const groups = chats.filter(c => c.id < 0)
      setChats(groups)
      setChat(groups.length ? String(groups[0].id) : '')
    }).catch(() => { if (active) setError('Не удалось загрузить список чатов') })
    return () => { active = false }
  }, [userId])
  const requestKey = [chat, period, gameDate, completed].join('/')
  useEffect(() => {
    if (!chat) return
    let active = true
    api.get('/api/belarus/ranking/' + chat + '?period=' + period)
      .then(({ rows }) => { if (active) setBoard({ key: requestKey, rows }) })
      .catch(() => { if (active) setBoard({ key: requestKey, error: 'Рейтинг временно недоступен' }) })
    return () => { active = false }
  }, [chat, period, requestKey])
  const current = board?.key === requestKey ? board : null
  return <section className="space-y-3 rounded-2xl bg-spotify-gray p-4">
    <h2 className="flex items-center gap-2 font-bold"><Trophy size={18} className="text-gold" />Рейтинг чата</h2>
    {error ? <p>{error}</p> : !chat ? <p className="text-sm text-spotify-text">Рейтинг доступен участникам общих чатов Дворецкого.</p> : <>
      <div className="flex flex-wrap gap-2">
        <select aria-label="Чат для рейтинга" value={chat} onChange={e => setChat(e.target.value)}
          className="max-w-full rounded-lg bg-spotify-dark p-2 text-sm">{chats.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
        <select aria-label="Период рейтинга" value={period} onChange={e => setPeriod(e.target.value)} className="rounded-lg bg-spotify-dark p-2 text-sm">
          <option value="day">Сегодня</option><option value="week">С понедельника</option>
        </select>
      </div>
      {!current ? <p className="text-sm text-spotify-text">Загрузка…</p>
        : current.error ? <p role="alert">{current.error}</p>
        : !current.rows.length ? <p className="text-sm text-spotify-text">Пока никто не завершил три раунда.</p>
        : <ol className="divide-y divide-white/5">{current.rows.map((r, i) => <li key={i}
          className={'flex items-center gap-3 py-2 text-sm ' + (r.me ? 'font-bold text-gold' : '')}>
          <span className="w-6 tabular-nums">{i + 1}</span><span className="min-w-0 flex-1 truncate">{r.name}{r.me && ' · ты'}</span>
          <span className="tabular-nums">{r.score.toLocaleString('ru-RU')} очк.</span>
        </li>)}</ol>}
    </>}
  </section>
}
