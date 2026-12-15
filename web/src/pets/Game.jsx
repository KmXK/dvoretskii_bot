import { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Camera,
  Ellipsis,
  Check,
  ChevronDown,
  ChevronRight,
  UserPlus,
  Heart,
  House,
  Plus,
  Rotate3D,
  RotateCcw,
  Timer,
  Share2,
  Sparkles,
  Volume2,
  VolumeX,
  X,
  Pencil,
  PawPrint,
} from 'lucide-react'
import '@fontsource-variable/nunito'
import { backgrounds, scene } from './scene'
import { loadWalkers } from './walkers'
import { coats } from './fur'
import { bows, rugs } from './model'
import Art from './icons'
import ShareCard from './ShareCard'
import './game.css'

const kinds = ['Кролик', 'Щенок', 'Котёнок']
const ears = [
  ['Вислоухий', 'Ушки торчком'],
  ['Спаниель', 'Корги'],
  ['Прямые ушки', 'Вислоухий'],
]
const rooms = ['Детская', 'Веранда', 'Мансарда']
const toys = ['Без игрушки', 'Мяч', 'Морковь', 'Утёнок']
const labels = {
  pets: 'Питомцы',
  room: 'Интерьер',
  yard: 'Во двор',
  album: 'Альбом',
  sponge: 'Губка',
  foam: 'Пенка',
  brush: 'Щётка',
  hand: 'Гладить',
}
const hints = ['за ушком', 'по спинке', 'по лобику']
const empty = { percent: 0, washed: false, secret: false }

function Dock({ items, select }) {
  return (
    <div className="paw-dock">
      {items.map((id) => (
        <button key={id} aria-label={labels[id]} onClick={() => select(id)}>
          <Art name={id} size={38} />
          {labels[id]}
        </button>
      ))}
    </div>
  )
}

function WashControls({ tool, select, progress, sound, toggleSound, snap, turn, close, tip, kind }) {
  const [more, setMore] = useState(false)
  const secondary = tool === 'foam' || tool === 'hand'
  function pick(id) {
    setMore(false)
    if (progress.washed && (id === 'sponge' || id === 'foam')) {
      tip('Шёрстка уже чистая')
      return
    }
    select(id)
    if (id === 'hand') tip('Погладь ' + hints[kind])
  }
  return (
    <footer>
      <section className="paw-progress" hidden={!more}>
        <div className="paw-row">
          <b>{progress.washed ? 'Расчёсывание' : 'Чистота'}</b>
          <b>{progress.percent}%</b>
        </div>
        <div className="paw-track">
          <div style={{ width: progress.percent + '%' }} />
        </div>
        <div className="paw-extras">
          {['foam', 'hand'].map((id) => (
            <button key={id} onClick={() => pick(id)} aria-pressed={tool === id}>
              <Art name={id} size={26} />
              {labels[id]}
            </button>
          ))}
          <button
            onClick={() => {
              turn()
              setMore(false)
            }}
          >
            <Rotate3D size={23} />
            Повернуть
          </button>
          <button onClick={toggleSound} aria-pressed={sound}>
            {sound ? <Volume2 size={22} /> : <VolumeX size={22} />}Звук
          </button>
          <button
            onClick={() => {
              setMore(false)
              tip('Погладь ' + hints[kind])
            }}
          >
            <Heart size={20} fill={progress.secret ? '#ef7270' : 'none'} />
            {progress.secret ? 'Любовь' : 'Секрет'}
          </button>
        </div>
      </section>
      <div className="paw-tools">
        <button
          className="paw-extra-toggle"
          aria-label="Ещё"
          aria-expanded={more}
          aria-pressed={secondary}
          onClick={() => setMore(!more)}
        >
          {secondary ? <Art name={tool} size={25} /> : <Ellipsis />}
        </button>
        <button aria-pressed={tool === 'sponge'} aria-label="Губка" onClick={() => pick('sponge')}>
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinejoin="round">
            <rect x="3" y="5" width="18" height="14" rx="2.5" />
            <path d="M3 11h18M7 15h8" strokeLinecap="round" />
          </svg>
        </button>
        <button aria-pressed={tool === 'brush'} aria-label="Щётка" onClick={() => pick('brush')}>
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.2"
            strokeLinejoin="round"
            strokeLinecap="round"
          >
            <path d="M3 7h15a3.5 3.5 0 0 1 0 7H3zM5 14v5m4-5v5m4-5v5m4-5v5" />
          </svg>
        </button>
        <button
          aria-label="Фото"
          onClick={() => {
            setMore(false)
            snap()
          }}
        >
          <Camera />
        </button>
        <button className="paw-close-wash" aria-label="Назад" onClick={close}>
          <X />
        </button>
      </div>
    </footer>
  )
}

function Face({ pet }) {
  const [, a, b] = coats[pet.coat]
  return (
    <span className="paw-face">
      <svg viewBox="0 0 52 52" width="48" height="48" stroke="#693e33" strokeWidth="1.7">
        {[-1, 1].map((side) => (
          <g key={side} transform={'translate(26 0) scale(' + side + ' 1)'}>
            {pet.kind === 0 ? (
              <ellipse cx="9" cy="15" rx="6" ry="13" fill={b} transform="rotate(15 9 15)" />
            ) : pet.kind === 1 ? (
              <ellipse cx="17" cy="25" rx="8" ry="13" fill={b} transform="rotate(-16 17 25)" />
            ) : (
              <path d="M5 16 19 6Q22 12 20 24Z" fill={b} />
            )}
          </g>
        ))}
        <ellipse cx="26" cy="30" rx="19" ry="16" fill={a} />
        <ellipse cx="26" cy="36" rx="9" ry="6" fill="#fff6e8" stroke="none" />
        <path d="M17 28v2m18-2v2m-10 4h2" stroke="#452625" strokeWidth="4" strokeLinecap="round" />
        <path d="M22 37q2 2 4-1 2 3 4 1" strokeLinecap="round" fill="none" />
      </svg>
    </span>
  )
}

function Editor({ draft, setDraft, onSave, busy }) {
  const change = (fields) => setDraft({ ...draft, ...fields })
  return (
    <form
      className="paw-editor"
      onSubmit={(e) => {
        e.preventDefault()
        onSave()
      }}
    >
      <div className="paw-row">
        <input
          aria-label="Имя"
          maxLength="18"
          placeholder="Имя"
          value={draft.name}
          onChange={(e) => change({ name: e.target.value })}
        />
        <button className="paw-cta" disabled={busy || !draft.name.trim()}>
          <Check size={18} />
          Готово
        </button>
      </div>
      <div className="paw-options">
        {kinds.map((kind, i) => (
          <button
            type="button"
            key={kind}
            aria-pressed={draft.kind === i}
            onClick={() => change({ kind: i })}
          >
            {kind}
          </button>
        ))}
      </div>
      <div className="paw-options">
        {ears[draft.kind].map((name, i) => (
          <button
            type="button"
            key={name}
            aria-pressed={draft.ears === i}
            onClick={() => change({ ears: i })}
          >
            {name}
          </button>
        ))}
      </div>
      <strong>Окрас · {coats[draft.coat][0]}</strong>
      <div className="paw-colors">
        {coats.map(([name, a, b], i) => (
          <button
            type="button"
            title={name}
            aria-label={name}
            key={name}
            style={{ background: 'linear-gradient(135deg,' + a + ' 58%,' + b + ' 58%)' }}
            onClick={() => change({ coat: i })}
            aria-pressed={draft.coat === i}
          />
        ))}
      </div>
    </form>
  )
}

function Studio({ home, slot, pick, setPick, busy, apply }) {
  const { category, item } = pick
  const cost = home.owned.includes(category + item) ? 0 : home.prices[category][item]
  const current = (category === 'bow' ? home.pets[slot] : home)[category]
  return (
    <>
      <div className="paw-options">
        {Object.entries({ room: 'Комната', rug: 'Коврик', toy: 'Игрушка', bow: 'Бантик' }).map(
          ([id, label]) => (
            <button
              key={id}
              aria-pressed={category === id}
              onClick={() => setPick({ category: id, item: (id === 'bow' ? home.pets[slot] : home)[id] })}
            >
              {label}
            </button>
          ),
        )}
      </div>
      <div className={'paw-swatches ' + category}>
        {home.prices[category].map((_, i) => (
          <button
            key={i}
            aria-label={category === 'room' ? rooms[i] : category === 'toy' ? toys[i] : String(i + 1)}
            aria-pressed={i === item}
            style={{ background: category === 'rug' ? rugs[i] : category === 'bow' ? bows[i] : '' }}
            onClick={() => setPick({ category, item: i })}
          >
            {category === 'room' ? (
              <img src={backgrounds[i]} alt="" />
            ) : category === 'toy' && i ? (
              <Art name={['', 'ball', 'carrot', 'duck'][i]} size={36} />
            ) : !i && category !== 'rug' ? (
              '×'
            ) : null}
          </button>
        ))}
      </div>
      <div className="paw-row">
        <b>{home.balance} 🐵</b>
        <button
          className="paw-cta"
          disabled={busy || current === item || home.balance < cost}
          onClick={() => apply(cost)}
        >
          {current === item
            ? 'Выбрано'
            : cost
              ? (home.balance < cost ? 'Нужно ' : 'Купить за ') + cost + ' 🐵'
              : 'Применить'}
        </button>
      </div>
    </>
  )
}

export default function Game({ read, write, exit, telegram, invite }) {
  const [home, setHome] = useState(null),
    [slot, setSlot] = useState(0),
    [mode, setMode] = useState('home')
  const [panel, setPanel] = useState(''),
    [draft, setDraft] = useState(null),
    [session, setSession] = useState(null)
  const [tool, setTool] = useState('sponge'),
    [progress, setProgress] = useState(empty),
    [pick, setPick] = useState(null)
  const [sound, setSound] = useState(true),
    [tip, setTip] = useState(''),
    [error, setError] = useState('')
  const [photo, setPhoto] = useState(''),
    [busy, setBusy] = useState(false),
    [visit, setVisit] = useState(null)
  const cursorRef = useRef()
  const canvas = useRef(),
    stage = useRef(),
    events = useRef(),
    timer = useRef(),
    sparks = useRef(),
    busyRef = useRef(false)
  const yard = mode === 'yard',
    care = mode === 'care',
    editing = mode === 'edit'
  const freshResult = panel === 'result' && session?.elapsed != null
  const pet =
    mode === 'invitation'
      ? home.invitation.pet
      : care && session.invited
        ? session.guest
        : editing
          ? draft
          : mode === 'album'
            ? visit.pet
            : care && session.daily
              ? home.guest
              : home?.pets[slot]
  const showTip = (msg) => {
    clearTimeout(timer.current)
    setTip(msg)
    timer.current = setTimeout(() => setTip(''), 2500)
  }
  const decor = mode === 'album' ? visit : mode === 'invitation' ? home.invitation : home
  const room = yard ? 3 : pick?.category === 'room' ? pick.item : (decor?.room ?? 0)
  const kind = pet?.kind,
    coat = pet?.coat,
    earStyle = pet?.ears,
    bow = pet?.bow
  function reset() {
    setMode('home')
    setPanel('')
    setPick(null)
    setTip('')
    setPhoto('')
    setSession(null)
    setProgress(empty)
  }
  function choose(i) {
    setSlot(i)
    reset()
  }
  function cursor(point) {
    if (!cursorRef.current) return
    cursorRef.current.hidden = !point
    if (point) cursorRef.current.style.transform = 'translate(' + point.x + 'px,' + point.y + 'px)'
  }
  function spark(kind, point) {
    const el = document.createElement('span')
    el.textContent = kind === 'hand' ? '♥' : kind === 'brush' ? '✦' : ''
    el.className = 'paw-fx ' + kind
    if (point.delay) el.style.animationDelay = point.delay + 'ms'
    el.style.left = point.x + 'px'
    el.style.top = point.y + 'px'
    sparks.current.append(el)
    el.onanimationend = () => el.remove()
  }
  async function send(action, fields, then) {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    try {
      const data = await write({ action, slot, revision: home.revision, day: home.day, ...fields })
      if (action !== 'begin' && action !== 'invite') setHome(data)
      then?.(data)
    } catch (e) {
      if (action === 'finish') reset()
      if (e.status === 409) setError(e.message)
      else showTip(e.message)
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }
  function begin(daily) {
    const invited = mode === 'invitation' || (freshResult && session.invited)
    send('begin', { daily, invite: invited ? invite : null }, ({ token }) => {
      setSession({ daily, token, invited, guest: invited ? pet : null, start: performance.now() })
      setPanel('')
      setMode('care')
      setTool('sponge')
      setProgress(empty)
    })
  }
  async function snap(pair = false, link = null) {
    try {
      const image = await stage.current.photo(pair)
      const title = link
        ? pair
          ? pet.name + ' · до и после ухода'
          : pet.name + ' ждёт тебя в «Чистых лапках»'
        : 'Снимок питомца'
      setPhoto({ image, title, ...link })
    } catch {
      showTip('Не удалось сделать снимок')
    }
  }
  function prepare(pair) {
    const details = pair ? { visit: home.album.indexOf(visit) } : {}
    send('invite', details, ({ code, url }) => {
      const fallback = new URL(window.location.href)
      fallback.search = '?invite=' + code
      fallback.hash = ''
      snap(pair, { code, url: url || fallback.href })
    })
  }
  function done(strokes) {
    const bounds = canvas.current.getBoundingClientRect()
    const count = pet.kind === 0 ? 29 : 16
    for (let i = 0; i < count; i++) {
      const a = (i / count) * 2 * Math.PI
      spark('brush', {
        delay: 90 * ((i * 7) % count),
        x: bounds.width * (0.5 + 0.32 * Math.cos(a)),
        y: bounds.height * (0.5 + 0.14 * Math.sin(a)),
      })
    }
    const elapsed = (performance.now() - session.start) / 1000
    const token = session.token
    setTip('')
    send('finish', { token, strokes }, (data) => {
      setSession({ ...session, elapsed })
      setVisit(data.album[0])
      setMode('album')
      setPanel('result')
    })
  }
  function edit(i, source) {
    setDraft({ ...source, slot: i })
    setPanel('')
    setMode('edit')
  }
  function open(id) {
    if (id === 'yard') {
      setMode(id)
      showTip('Коснись травы, чтобы бросить мяч')
    } else if (id === 'room') {
      setPick({ category: 'room', item: home.room })
      setMode('studio')
    } else setPanel(id)
  }
  useEffect(() => {
    events.current = {
      done,
      choose,
      spark,
      cursor,
      tip: showTip,
      tool: (id) => setTool(id),
      change: (next) => setProgress(next),
    }
  })
  useEffect(() => {
    let live = true
    Promise.all([read(), loadWalkers()])
      .then(([data]) => {
        if (live) {
          setHome(data)
          setSlot(data.favorite)
          if (data.invitation) setMode('invitation')
        }
      })
      .catch((e) => {
        if (live) setError(e.message)
      })
    try {
      stage.current = scene(
        canvas.current,
        new Proxy(
          {},
          {
            get:
              (_, key) =>
              (...args) =>
                events.current[key](...args),
          },
        ),
      )
    } catch (e) {
      console.error(e)
      setError('Для игры нужен браузер с WebGL 2')
    }
    return () => {
      live = false
      clearTimeout(timer.current)
      stage.current?.destroy()
    }
  }, [read])
  useEffect(() => {
    if (kind == null || !stage.current) return
    const option = (id, defaultValue) => (pick?.category === id ? pick.item : defaultValue)
    stage.current.setup({
      room,
      mode,
      pet: { kind, coat, ears: earStyle, bow: option('bow', bow) },
      pets: home.pets,
      rugId: option('rug', decor.rug),
      toyId: option('toy', decor.toy),
    })
  }, [mode, kind, coat, earStyle, bow, home, pick, room, decor])
  useEffect(() => {
    stage.current?.update({ name: pet?.name, sound, tool: care ? tool : 'hand' })
  })
  const daily = home && home.paid !== home.day
  return (
    <div className="paws" style={{ '--image': 'url(' + backgrounds[room] + ')' }}>
      <main
        className={care ? 'paw-wash' : freshResult ? 'paw-finished' : ''}
        data-hop={freshResult && pet.kind === 0}
      >
        <canvas ref={canvas} aria-label="Питомцы в 3D" />
        <div className="paw-sparks" aria-hidden="true" ref={sparks} />
        {care && tool === 'hand' && (
          <div className="paw-cursor" ref={cursorRef} hidden>
            <Art name={tool} size={49} />
          </div>
        )}
        {error ? (
          <section className="paw-sheet">
            <p>{error}</p>
            <button
              className="paw-cta"
              onClick={() => (invite ? location.replace(location.pathname) : location.reload())}
            >
              Открыть заново
            </button>
          </section>
        ) : !home ? (
          <span className="paw-load">Открываем домик…</span>
        ) : (
          <>
            {!care && (
              <header>
                {exit || mode !== 'home' ? (
                  <button className="paw-round" aria-label="Назад" onClick={mode === 'home' ? exit : reset}>
                    <ArrowLeft />
                  </button>
                ) : null}
                <button className="paw-name" disabled={mode !== 'home'} onClick={() => open('pets')}>
                  <PawPrint size={21} fill="currentColor" />
                  <b>
                    {yard ? 'Во дворе' : editing ? 'Мой питомец' : mode === 'studio' ? 'Интерьер' : pet.name}
                  </b>
                  {mode === 'home' && <ChevronDown size={17} />}
                </button>
                <div className="paw-actions">
                  <button
                    className="paw-round"
                    aria-label="Звук"
                    aria-pressed={sound}
                    onClick={() => setSound(!sound)}
                  >
                    {sound ? <Volume2 /> : <VolumeX />}
                  </button>
                  <button className="paw-round" aria-label="Фото" onClick={() => snap()}>
                    <Camera />
                  </button>
                </div>
              </header>
            )}
            {freshResult && !photo && (
              <div className="paw-praise" role="status">
                <Sparkles size={17} />{' '}
                {['Шёрстка пахнет солнышком!', 'Лапки так и блестят!', 'Теперь можно мурчать!'][pet.kind]}
              </div>
            )}
            {mode === 'home' && (
              <>
                <button className="paw-daily" onClick={() => open('daily')}>
                  <span className="paw-sun">
                    <Sparkles size={20} />
                  </span>
                  Гость дня
                  <strong>{daily ? '+20 🐵' : home.bonus !== home.day ? '+5 🐵' : '♥'}</strong>
                  <ChevronRight size={16} />
                </button>
                <button className="paw-daily paw-invite" disabled={busy} onClick={() => prepare(false)}>
                  <UserPlus size={19} />
                  Пригласить
                </button>
                <footer>
                  <button className="paw-cta paw-play" disabled={busy} onClick={() => begin(false)}>
                    <Art name="care" size={34} />
                    Почистить
                  </button>
                  <Dock items={['pets', 'room', 'yard', 'album']} select={open} />
                </footer>
              </>
            )}
            {mode === 'invitation' && (
              <section className="paw-sheet paw-guest">
                <h2>{home.invitation.secret == null ? 'Приглашение в игру' : 'Лапки чистые!'}</h2>
                <p>
                  {pet.name} · {kinds[pet.kind]} · {coats[pet.coat][0]} {home.invitation.secret ? '♥' : ''}
                </p>
                <div className="paw-row">
                  {home.invitation.secret != null ? (
                    <button onClick={() => snap(true)}>
                      <Camera size={19} />
                      До и после
                    </button>
                  ) : (
                    <button onClick={reset}>В мой домик</button>
                  )}
                  <button className="paw-cta" disabled={busy} onClick={() => begin(false)}>
                    Почистить
                  </button>
                </div>
              </section>
            )}
            {yard && (
              <footer>
                <button className="paw-cta" onClick={reset}>
                  <House size={21} />В домик
                </button>
              </footer>
            )}
            {care && (
              <WashControls
                tool={tool}
                select={setTool}
                progress={progress}
                sound={sound}
                toggleSound={() => setSound(!sound)}
                snap={snap}
                turn={() => stage.current.turn()}
                close={reset}
                tip={showTip}
                kind={pet.kind}
              />
            )}
            {editing && (
              <section className="paw-sheet paw-edit">
                <Editor
                  draft={draft}
                  setDraft={setDraft}
                  busy={busy}
                  onSave={() => send('save', draft, () => choose(draft.slot))}
                />
              </section>
            )}
            {mode === 'studio' && (
              <section className="paw-sheet paw-studio">
                <Studio
                  {...{ home, slot, pick, setPick, busy }}
                  apply={(price) => send('decorate', { ...pick, price }, () => showTip('Готово!'))}
                />
              </section>
            )}
            {panel && !photo && (
              <div className={'paw-modal ' + (panel === 'result' ? 'paw-result' : '')} onClick={reset}>
                <section
                  className="paw-sheet"
                  role="dialog"
                  aria-label={freshResult ? 'Результат ухода' : undefined}
                  aria-modal={freshResult ? undefined : true}
                  onClick={(e) => e.stopPropagation()}
                >
                  {!freshResult && (
                    <div className="paw-row">
                      <h2>
                        {
                          {
                            pets: 'Мои питомцы',
                            album: 'Альбом',
                            daily: 'Гость дня',
                            result: pet.name + ' · чистюля!',
                          }[panel]
                        }
                      </h2>
                      <button aria-label="Закрыть" onClick={reset}>
                        <X />
                      </button>
                    </div>
                  )}
                  {panel === 'pets' && (
                    <>
                      {home.pets.length < 12 && (
                        <button
                          className="paw-add"
                          onClick={() =>
                            edit(home.pets.length, { name: 'Плюша', kind: 1, coat: 3, ears: 0, bow: 0 })
                          }
                        >
                          <Plus size={19} />
                          Завести питомца
                        </button>
                      )}
                      {home.pets.map((p, i) => (
                        <div className="paw-list" key={i}>
                          <button onClick={() => choose(i)}>
                            <Face pet={p} />
                            <span>
                              <b>{p.name}</b>
                              <small>
                                {kinds[p.kind]} · {coats[p.coat][0]}
                              </small>
                            </span>
                          </button>
                          <button
                            aria-label="В профиль"
                            onClick={() => send('favorite', { slot: i }, () => showTip('Любимец в профиле'))}
                          >
                            <Heart size={21} fill={home.favorite === i ? '#fb8b84' : 'none'} />
                          </button>
                          <button aria-label="Изменить" onClick={() => edit(i, p)}>
                            <Pencil size={20} />
                          </button>
                        </div>
                      ))}
                    </>
                  )}
                  {panel === 'daily' && (
                    <>
                      <div className="paw-list">
                        <Face pet={home.guest} />
                        <b>{home.guest.name}</b>
                      </div>
                      <p>{home.story}</p>
                      <p className="paw-reward">
                        {daily ? 'За уход +20 🐵 · ' : ''}
                        {home.bonus !== home.day ? 'За секрет +5 🐵' : 'Все награды получены'}
                      </p>
                      <button className="paw-cta" disabled={busy} onClick={() => begin(true)}>
                        Почистить
                      </button>
                    </>
                  )}
                  {panel === 'album' &&
                    (home.album.length ? (
                      home.album.map((v, i) => (
                        <div className="paw-list" key={i}>
                          <button
                            onClick={() => {
                              setVisit(v)
                              setPanel('result')
                              setMode('album')
                            }}
                          >
                            <Face pet={v.pet} />
                            <span>
                              <b>
                                {v.pet.name} {v.secret ? '♥' : ''}
                              </b>
                              <small>
                                {v.day.split('-').reverse().join('.')} · {coats[v.pet.coat][0]}
                              </small>
                            </span>
                            <ChevronRight />
                          </button>
                        </div>
                      ))
                    ) : (
                      <p>Здесь появятся снимки до и после ухода.</p>
                    ))}
                  {panel === 'result' && (
                    <>
                      <div className="paw-summary">
                        {freshResult && (
                          <span>
                            <Timer size={16} />
                            {session.elapsed.toFixed(1).replace('.', ',')} с
                          </span>
                        )}
                        {visit.secret && (
                          <span>
                            {['Ушки расслаблены', 'Лапка в твоей руке', 'Мурчит от счастья'][pet.kind]} ♥
                          </span>
                        )}
                        {freshResult && home.reward > 0 && <span>+{home.reward} 🐵</span>}
                      </div>
                      <div className="paw-row">
                        <button onClick={() => snap(true)}>
                          <Camera size={19} />
                          До и после
                        </button>
                        {freshResult && (
                          <button disabled={busy} onClick={() => begin(session.daily)}>
                            <RotateCcw size={17} /> Ещё раз
                          </button>
                        )}
                        {(visit.daily || visit.invited) && home.pets.length < 12 ? (
                          <button onClick={() => edit(home.pets.length, pet)}>Взять домой</button>
                        ) : (
                          <button onClick={reset}>В домик</button>
                        )}
                      </div>
                      <button className="paw-cta" disabled={busy} onClick={() => prepare(true)}>
                        <Share2 size={19} />
                        Поделиться результатом
                      </button>
                    </>
                  )}
                </section>
              </div>
            )}
            {photo && (
              <ShareCard card={photo} close={() => setPhoto('')} telegram={telegram} showTip={showTip} />
            )}
            {tip && (
              <span role="status" className="paw-tip">
                {tip}
              </span>
            )}
          </>
        )}
      </main>
    </div>
  )
}
