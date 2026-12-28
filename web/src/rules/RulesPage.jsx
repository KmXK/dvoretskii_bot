import { useEffect, useRef, useState } from 'react'
import { Check, ChevronDown, ChevronLeft, Plus, Share2, X } from 'lucide-react'
import WebApp from '@twa-dev/sdk'
import { api } from '../api/client'
import './rules.css'

const modes = { contains: 'Содержит', exact: 'Точно', regex: 'Регулярное выражение' }
const blank = () => ({
  key: '',
  mode: 'contains',
  sensitive: false,
  users: [0],
  answers: [{ text: '', weight: 1000 }],
  editable: true,
})
const toggle = (list, id) => (list.includes(id) ? list.filter((i) => i !== id) : [...list, id])
const balance = (answers) =>
  answers.map((a, i) => ({ ...a, weight: Math.floor(1000 / answers.length) + Number(i < 1000 % answers.length) }))
const refOf = ({ id, revision }) => ({ id, revision })
const title = (a) => a.text ?? a.label
const url = (chat, key) => '/api/rules/' + chat + (key ? '?draft=' + key : '')
function append(form, items) {
  const answers = [...form.answers]
  for (const item of items) {
    if (item.token && answers.some((a) => a.token === item.token)) continue
    const empty = answers.findIndex((a) => a.text?.trim() === '')
    if (empty < 0) answers.push(item)
    else answers[empty] = { ...item, weight: answers[empty].weight }
  }
  return { ...form, answers: answers.length === form.answers.length ? answers : balance(answers) }
}

function Sheet({ heading, close, children }) {
  const dialog = useRef(null)
  useEffect(() => {
    const node = dialog.current
    node.showModal()
    return () => node.close()
  }, [])
  return (
    <dialog ref={dialog} onCancel={close}>
      <header>
        <h2>{heading}</h2>
        <button aria-label="Закрыть" onClick={close}>
          <X size={18} />
        </button>
      </header>
      {children}
    </dialog>
  )
}

function Choice({ active, children, ...props }) {
  return (
    <button className="choice" aria-pressed={active} {...props}>
      <span>{children}</span>
      {active !== undefined && <i>{active && <Check size={16} />}</i>}
    </button>
  )
}

function openChat(link) {
  if (WebApp.initData) WebApp.openTelegramLink(link)
  else window.open(link, '_blank', 'noopener')
}

function MediaPreview({ answer, rule, chat, draft, local }) {
  const [remote, setRemote] = useState()
  const { media, index, token } = answer
  const { id, revision } = rule
  useEffect(() => {
    if (local || !['photo', 'audio', 'video'].includes(media)) return
    const controller = new AbortController()
    let link
    api
      .raw(url(chat, draft), {
        method: 'POST',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'media', id, revision, index, token }),
      })
      .then(async (res) => {
        if (!res.ok) return
        const blob = await res.blob()
        if (!controller.signal.aborted) {
          link = URL.createObjectURL(blob)
          setRemote(link)
        }
      })
      .catch(() => {}) // A Telegram preview remains available when the file is too large.
    return () => {
      controller.abort()
      if (link) URL.revokeObjectURL(link)
    }
  }, [chat, draft, id, index, local, media, revision, token])
  const src = local || remote
  if (!src) return null
  return media === 'photo' ? (
    <img src={src} alt="Фото" />
  ) : media === 'audio' ? (
    <audio controls src={src} />
  ) : (
    <video controls src={src} />
  )
}

export default function RulesPage({ target }) {
  const [, initial, token] = target
  const [chat, setChat] = useState(+initial)
  const [data, setData] = useState()
  const [draft, setDraft] = useState(token)
  const [form, setForm] = useState()
  const [sheet, setSheet] = useState('')
  const [query, setQuery] = useState('')
  const [paused, setPaused] = useState(false)
  const [selected, setSelected] = useState([])
  const [targets, setTargets] = useState([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState(false)
  const file = useRef(null)
  const previews = useRef(new Map())
  useEffect(() => {
    const blobs = previews.current
    let active = true
    api
      .get(url(initial, token))
      .then((result) => {
        if (!active) return
        setData(result)
        if (result.form) {
          setForm(append(result.form, result.received))
          setWaiting(!result.received.length)
        }
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
      blobs.forEach((link) => URL.revokeObjectURL(link))
      blobs.clear()
    }
  }, [initial, token])

  function patch(changes) {
    setForm((prev) => ({ ...prev, ...changes }))
  }
  function close() {
    setSheet('')
  }
  function back() {
    previews.current.forEach((link) => URL.revokeObjectURL(link))
    previews.current.clear()
    close()
    setForm(null)
    setDraft(null)
    setWaiting(false)
    setError('')
    setNotice('')
  }
  async function run(fn) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await fn()
    } catch (e) {
      close()
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function refresh(id = chat) {
    const result = await api.get(url(id))
    setData(result)
    setChat(id)
    back()
  }
  function mutate(payload, message) {
    run(async () => {
      await api.post(url(chat, payload.action === 'save' ? draft : null), payload)
      back()
      if (payload.action === 'save') {
        setQuery('')
        setPaused(false)
      }
      await refresh()
      setNotice(message)
    })
  }
  async function begin() {
    if (draft) return draft
    const result = await api.post(url(chat), { action: 'begin' })
    setDraft(result.key)
    return result.key
  }
  function prompt(kind) {
    close()
    run(async () => {
      const key = await begin()
      const { url: link } = await api.post(url(chat, key), { action: 'prompt', kind, form })
      setWaiting(true)
      openChat(link)
    })
  }
  function collect() {
    run(async () => {
      const { received } = await api.post(url(chat, draft), { action: 'collect' })
      if (!received.length) throw Error('Пока нет ответа на сообщение бота')
      setForm((prev) => append(prev, received))
      setWaiting(false)
    })
  }
  function upload(e) {
    const files = Array.from(e.target.files)
    e.target.value = ''
    if (!files.length) return
    run(async () => {
      const key = await begin()
      for (const f of files) {
        if (f.size > 10485760) throw Error('Для файлов больше 10 МБ используйте чат с ботом')
        const body = new FormData()
        body.append('media', f)
        const answer = await api.post(url(chat, key), body)
        previews.current.set(answer.token, URL.createObjectURL(f))
        setForm((prev) => append(prev, [answer]))
      }
    })
  }
  if (!data)
    return (
      <main className="rules-app">
        <p>{error || 'Загружаю правила…'}</p>
        {error && <button onClick={() => run(() => refresh())}>Открыть список</button>}
      </main>
    )
  const { rules, chats, people } = data
  const filtered = rules.filter(
    (r) =>
      (!paused || !r.on) && [r.key, ...r.answers.map(title)].join(' ').toLowerCase().includes(query.toLowerCase()),
  )
  const recipients = Object.keys(chats)
    .map(Number)
    .filter((id) => id !== chat)
  const saved = rules.find((r) => r.id === form?.id)
  const total = form?.answers.reduce((n, a) => n + Number(a.weight), 0)
  const userName = (id) => (id === 0 ? 'Все участники' : people[id] || 'Участник из другого чата')
  function share(group) {
    setSelected(group)
    setTargets([])
    setSheet('Поделиться')
  }
  function edit(rule) {
    back()
    setForm(rule)
    window.scrollTo(0, 0)
  }
  function changeAnswer(i, value) {
    patch({ answers: form.answers.map((a, j) => (j === i ? { ...a, ...value } : a)) })
  }
  function preview(a) {
    run(async () => {
      const result = await api.post(url(chat), { action: 'preview', ...refOf(form), index: a.index })
      openChat(result.url)
    })
  }
  const pick = (label, value) => (
    <button type="button" className="pick" onClick={() => setSheet(label)}>
      {value}
      <ChevronDown size={18} />
    </button>
  )
  return (
    <main className="rules-app" aria-busy={busy}>
      {error && (
        <div role="alert">
          {error}
          <button onClick={() => setError('')}>
            <X size={16} />
          </button>
        </div>
      )}
      {notice && <p role="status">{notice}</p>}
      {!form ? (
        <>
          <header>
            <div>
              <small>Дворецкий</small>
              <h1>Автоответы</h1>
            </div>
            <button className="gold" onClick={() => (WebApp.initData ? WebApp.close() : location.assign('/'))}>
              В чат
            </button>
          </header>
          {pick('Выберите чат', chats[chat])}
          <nav>
            {['Правила', 'На паузе'].map((name, i) => (
              <button key={name} aria-pressed={paused === !!i} onClick={() => setPaused(!!i)}>
                {name}
              </button>
            ))}
          </nav>
          <input
            type="search"
            placeholder="Поиск по фразе или ответу"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <header>
            <small>Найдено · {filtered.length}</small>
            <button
              className="gold"
              disabled={!filtered.length}
              onClick={() => {
                setSelected([])
                setSheet('Выбрать правила')
              }}
            >
              Поделиться
            </button>
          </header>
          <section>
            {filtered.map((r) => (
              <article key={r.id}>
                <button className="item" onClick={() => edit(r)}>
                  {r.key}
                  <small>
                    {r.users.includes(0) ? '' : r.users.map(userName).join(', ') + ' · '}
                    {r.answers.length ? title(r.answers[0]) : 'Нет ответов'}{' '}
                    {r.answers.length > 1 ? ' +' + (r.answers.length - 1) : ''}
                  </small>
                </button>
                <button className="share" aria-label="Поделиться правилом" onClick={() => share([r])}>
                  <Share2 size={19} />
                </button>
                <button
                  role="switch"
                  aria-label="Активно"
                  aria-checked={r.on}
                  disabled={!r.local}
                  onClick={() => mutate({ action: 'toggle', ...refOf(r) })}
                />
              </article>
            ))}
            {!filtered.length && <p>Нет правил</p>}
          </section>
          <button className="primary" onClick={() => edit(blank())}>
            <Plus size={18} /> Новое правило
          </button>
        </>
      ) : (
        <>
          <header>
            <button onClick={back}>
              <ChevronLeft size={17} /> Назад
            </button>
            <small>{chats[chat]}</small>
          </header>
          <h2>{saved ? 'Правило №' + saved.id : 'Новое правило'}</h2>
          {!form.editable ? (
            <p>Фразу и ответы меняет автор или администратор исходного чата.</p>
          ) : (
            form.shared && <p>Изменения фразы и ответов применятся во всех подключённых чатах.</p>
          )}
          <form
            onSubmit={(e) => {
              e.preventDefault()
              mutate({ ...form, action: 'save' }, 'Правило сохранено')
            }}
          >
            <fieldset disabled={!form.editable || busy}>
              <label>Сообщение</label>
              {pick('Совпадение', modes[form.mode])}
              <input
                required
                maxLength={512}
                placeholder="Фраза"
                value={form.key}
                onChange={(e) => patch({ key: e.target.value })}
              />
              <label>
                <input
                  type="checkbox"
                  checked={form.sensitive}
                  onChange={(e) => patch({ sensitive: e.target.checked })}
                />{' '}
                Учитывать регистр
              </label>
              <label>От кого</label>
              {pick('От кого', form.users.map(userName).join(', ') || 'Выберите участников')}
            </fieldset>
            <h2>Варианты ответа</h2>
            {form.answers.map((a, i) => {
              const src = previews.current.get(a.token)
              return (
                <div key={a.token ?? (a.index !== undefined ? 'saved-' + a.index : 'text-' + i)}>
                  {a.media && <MediaPreview local={src} answer={a} rule={form} chat={chat} draft={draft} />}
                  <div className="answer">
                    {a.text !== undefined ? (
                      <textarea
                        required
                        disabled={!form.editable}
                        rows={1}
                        placeholder="Текст"
                        maxLength={4096}
                        value={a.text}
                        onChange={(e) => changeAnswer(i, { text: e.target.value })}
                      />
                    ) : (
                      <button
                        type="button"
                        className="attachment"
                        disabled={a.index === undefined || a.label.startsWith('Реакция')}
                        onClick={() => preview(a)}
                      >
                        {a.label}
                        {a.index !== undefined && !a.label.startsWith('Реакция') ? ' ↗' : ''}
                        {a.caption && <small>{a.caption}</small>}
                      </button>
                    )}
                    <input
                      aria-label="Вероятность"
                      type="number"
                      disabled={!form.editable}
                      min="0"
                      max="100"
                      step="0.1"
                      required
                      value={a.weight === '' ? '' : a.weight / 10}
                      onChange={(e) =>
                        changeAnswer(i, { weight: e.target.value === '' ? '' : Math.round(+e.target.value * 10) })
                      }
                    />
                    %
                    {form.editable && (
                      <button
                        type="button"
                        aria-label="Удалить ответ"
                        onClick={() => patch({ answers: form.answers.filter((_, j) => j !== i) })}
                      >
                        <X size={17} />
                      </button>
                    )}
                  </div>
                </div>
              )
            })}
            {form.editable && (
              <>
                <input ref={file} type="file" hidden multiple accept="image/*,video/*,audio/*" onChange={upload} />
                {waiting && (
                  <button type="button" className="primary" onClick={collect}>
                    Получить ответ из Telegram
                  </button>
                )}
                <div className="actions">
                  <button type="button" onClick={() => setSheet('Добавить медиа')}>
                    Медиа
                  </button>
                  <button type="button" onClick={() => prompt('reaction')}>
                    Реакция
                  </button>
                  <button
                    type="button"
                    onClick={() => patch({ answers: balance([...form.answers, { text: '' }]) })}
                  >
                    Текст
                  </button>
                  <button type="button" onClick={() => patch({ answers: balance(form.answers) })}>
                    Поровну
                  </button>
                </div>
                <p>{total > 1000 ? 'Сумма превышает 100%' : 'Без ответа · ' + (1000 - total) / 10 + '%'}</p>
                <button
                  className="primary"
                  disabled={busy || !form.answers.length || !form.users.length || total > 1000}
                >
                  Сохранить
                </button>
              </>
            )}
          </form>
          {saved && saved.local && (
            <button className="danger" onClick={() => setSheet('Убрать правило?')}>
              Убрать из этого чата
            </button>
          )}
        </>
      )}
      {sheet && (
        <Sheet heading={sheet} close={close}>
          {sheet === 'Выберите чат' &&
            Object.entries(chats).map(([id, name]) => (
              <Choice
                key={id}
                active={chat === +id}
                onClick={() => {
                  close()
                  setQuery('')
                  setPaused(false)
                  run(() => refresh(+id))
                }}
              >
                {name}
              </Choice>
            ))}
          {sheet === 'Совпадение' &&
            Object.entries(modes).map(([mode, name]) => (
              <Choice
                key={mode}
                active={form.mode === mode}
                onClick={() => {
                  patch({ mode })
                  close()
                }}
              >
                {name}
              </Choice>
            ))}
          {sheet === 'От кого' && (
            <>
              {[0, ...Object.keys(people).map(Number)].map((id) => (
                <Choice
                  key={id}
                  active={form.users.includes(id)}
                  onClick={() => patch({ users: id ? toggle(form.users.filter(Boolean), id) : [0] })}
                >
                  {userName(id)}
                </Choice>
              ))}
              <button className="primary" disabled={!form.users.length} onClick={close}>
                Готово
              </button>
            </>
          )}
          {sheet === 'Убрать правило?' && (
            <>
              <p>
                {saved.shared ? 'В других чатах правило останется.' : 'Это последний чат. Правило будет удалено.'}
              </p>
              <button
                className="danger"
                onClick={() => mutate({ action: 'remove', ...refOf(saved) }, 'Правило убрано')}
              >
                Убрать
              </button>
            </>
          )}
          {sheet === 'Добавить медиа' && (
            <>
              <Choice
                onClick={() => {
                  close()
                  file.current.click()
                }}
              >
                Из галереи или файлов
              </Choice>
              <Choice onClick={() => prompt('media')}>Отправить в чат с ботом</Choice>
              <p>Каждый файл станет отдельным вариантом ответа. Файлы из галереи отправляются в личку с ботом.</p>
            </>
          )}
          {sheet === 'Выбрать правила' && (
            <>
              <button
                className="gold"
                onClick={() => setSelected(selected.length === filtered.length ? [] : filtered)}
              >
                {selected.length === filtered.length ? 'Снять выбор' : 'Выбрать все'}
              </button>
              {filtered.map((r) => (
                <Choice key={r.id} active={selected.includes(r)} onClick={() => setSelected(toggle(selected, r))}>
                  {r.key}
                </Choice>
              ))}
              <button disabled={!selected.length} className="primary" onClick={() => share(selected)}>
                Выбрать чаты · {selected.length}
              </button>
            </>
          )}
          {sheet === 'Поделиться' && (
            <>
              <strong>{selected.length === 1 ? selected[0].key : 'Выбрано правил · ' + selected.length}</strong>
              {!recipients.length && <p>Нет других чатов с включёнными автоответами.</p>}
              {recipients.map((id) => {
                const count = selected.filter((r) => !r.chats.includes(id)).length
                return (
                  <Choice
                    key={id}
                    disabled={!count}
                    active={targets.includes(id)}
                    onClick={() => setTargets(toggle(targets, id))}
                  >
                    {chats[id]}
                    <small>{count ? 'Активировать сразу · ' + count : 'Уже подключено'}</small>
                  </Choice>
                )
              })}
              <p>В новых чатах правила включатся сразу. Фраза и ответы будут общими, пауза действует отдельно.</p>
              <button
                className="primary"
                disabled={!targets.length || busy}
                onClick={() =>
                  mutate(
                    { action: 'share', rules: selected.map(refOf), targets },
                    'Подключено в чатах · ' + targets.length,
                  )
                }
              >
                Поделиться
              </button>
            </>
          )}
        </Sheet>
      )}
    </main>
  )
}
