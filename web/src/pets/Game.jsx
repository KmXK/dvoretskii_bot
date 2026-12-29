import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Camera,
  Check,
  ChevronDown,
  ChevronRight,
  UserPlus,
  Heart,
  House,
  Package,
  Soup,
  Briefcase,
  Rotate3D,
  RotateCcw,
  Timer,
  Share2,
  ScanLine,
  Sparkles,
  Volume2,
  VolumeX,
  X,
  Pencil,
  PawPrint,
} from 'lucide-react'
import '@fontsource-variable/nunito'
import { backdrops, backgrounds, scene, yardRoom } from './scene'
import { loadWalkers } from './walkers'
import { coats, rarity } from './fur'
import { bows, rugs } from './model'
import Art from './icons'
import Shop from './Shop'
import Park from './Park.jsx'
import ShareCard from './ShareCard'
import { Album, Weather } from './Home'
import { useWeather } from './weather'
import { balls } from './yardBall'
import './game.css'
import './home.css'

const kinds = ['Кролик', 'Щенок', 'Котёнок']
const rooms = ['Детская', 'Веранда', 'Мансарда', 'Оранжерея', 'Клубничная кухня', 'Библиотека']
const toys = [
  { name: 'Без игрушки', icon: 'noToy' },
  { name: 'Мяч', icon: 'ball' },
  { name: 'Морковь', icon: 'carrot' },
  { name: 'Утёнок', icon: 'duck' },
  { name: 'Клубок', icon: 'yarn' },
  { name: 'Мышка', icon: 'mouse' },
  { name: 'Пирамидка', icon: 'rings' },
]
const labels = {
  pets: 'Питомцы',
  shop: 'Магазин',
  room: 'Интерьер',
  yard: 'Во двор',
  album: 'Альбом',
  sponge: 'Губка',
  foam: 'Пенка',
  brush: 'Щётка',
  hand: 'Гладить',
}
const hints = ['за ушком', 'по спинке', 'по лобику']
const empty = { percent: 0, stage: 'foam', secret: false }

function PetCard({ pet, tiers }) {
  return (
    <div className="paw-card">
      <strong>{pet.name}</strong>
      <span>
        {kinds[pet.kind]} · {coats[pet.coat][0]}
      </span>
      <small>
        <Sparkles size={14} />
        {rarity(tiers, pet.coat)}
      </small>
    </div>
  )
}

function Dock({ items, select, active, stage, styles }) {
  return (
    <div className="paw-dock">
      {items.map((id) => (
        <button
          key={id}
          disabled={stage && id !== stage && id !== 'hand'}
          aria-label={labels[id]}
          onClick={() => select(id)}
          aria-pressed={active === id}
        >
          <Art name={id} variant={styles?.[id]} size={38} />
          {labels[id]}
        </button>
      ))}
    </div>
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
            aria-label={category === 'room' ? rooms[i] : category === 'toy' ? toys[i].name : String(i + 1)}
            aria-pressed={i === item}
            style={{ background: category === 'rug' ? rugs[i] : category === 'bow' ? bows[i] : '' }}
            onClick={() => setPick({ category, item: i })}
          >
            {category === 'room' ? (
              <img src={backgrounds[i]} alt="" />
            ) : category === 'toy' ? (
              <Art name={toys[i].icon} size={36} />
            ) : !i && category !== 'rug' ? (
              '×'
            ) : null}
          </button>
        ))}
      </div>
      <div className="paw-row">
        <b>
          {category === 'room' ? rooms[item] : category === 'toy' ? toys[item].name : ''} {home.balance} 🐵
        </b>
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

export default function Game({ read, write, exit, telegram, invite, restart, openBrowser, startPark }) {
  const [park, setPark] = useState(false)
  const [home, setHome] = useState(null),
    [slot, setSlot] = useState(0),
    [mode, setMode] = useState('home')
  const [panel, setPanel] = useState(''),
    [draft, setDraft] = useState(null),
    [session, setSession] = useState(null)
  const [tool, setTool] = useState('foam'),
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
  const sky = useWeather(!!home?.pets.length)
  const entering = mode === 'yard' && sky === null
  const sceneMode = entering ? 'home' : mode
  const yard = sceneMode === 'yard',
    care = mode === 'care',
    editing = mode === 'edit'
  const winter = sky && (sky.type === 'Снег' || sky.temp <= 0)
  const [ball, setBall] = useState(() => {
    try {
      const saved = localStorage.getItem('paws-yard-ball')
      return balls.some((b) => b.id === saved) ? saved : balls[0].id
    } catch {
      return balls[0].id
    }
  })
  function chooseBall(id) {
    setBall(id)
    try {
      localStorage.setItem('paws-yard-ball', id)
    } catch {
      /* Storage is optional in private webviews. */
    }
  }
  const [leaving, setLeaving] = useState(false)
  const [revealing, setRevealing] = useState(false)
  const [rescueCarrier, setRescueCarrier] = useState(false)
  const [clock, setClock] = useState(0)
  const delivery = home?.delivery[0]
  const carrier = mode === 'carrier'
  const box = mode === 'box' || (mode === 'home' && !home?.pets.length)
  const rescue = box || (carrier && rescueCarrier) || (care && session.rescue)
  const freshResult = panel === 'result' && session?.elapsed != null
  const pet = rescue
    ? delivery
    : mode === 'invitation'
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
  const room = yard ? yardRoom + Number(winter) : pick?.category === 'room' ? pick.item : (decor?.room ?? 0)
  const kind = pet?.kind,
    coat = pet?.coat,
    earStyle = pet?.ears,
    bow = pet?.bow
  function reset() {
    setRevealing(false)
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
      if (data.achievement) showTip(data.achievement)
    } catch (e) {
      if (action === 'finish') reset()
      if (e.status === 409) setError(e.message)
      else showTip(e.message)
    } finally {
      busyRef.current = false
      setBusy(false)
    }
  }
  function unwrap() {
    send('open', {}, () => {
      setRevealing(true)
      parcel()
    })
  }
  function parcel() {
    setPanel('')
    setMode(home.pets.length ? 'box' : 'home')
  }
  function pack(isRescue, i = slot) {
    setSlot(i)
    setRescueCarrier(isRescue)
    setPanel('')
    setMode('carrier')
  }
  function departed() {
    send('release', { rescue: rescueCarrier }, (data) => choose(data.favorite)).finally(() =>
      setLeaving(false),
    )
  }
  function fed() {
    setMode('home')
    showTip('Вкусно! ♥')
  }
  function decision() {
    return (
      <div className="paw-row paw-decision">
        <button disabled={busy} onClick={() => pack(true)}>
          <Briefcase size={18} />В переноску
        </button>
        {home.pets.length < 12 ? (
          <button
            className="paw-cta"
            disabled={busy}
            onClick={() => send('adopt', {}, (data) => choose(data.pets.length - 1))}
          >
            <Heart size={17} />
            Оставить
          </button>
        ) : (
          <button
            onClick={() => {
              reset()
              open('pets')
            }}
          >
            Дома 12 из 12
          </button>
        )}
      </div>
    )
  }
  function begin(daily, fromBox = false) {
    const invited = mode === 'invitation' || (freshResult && session.invited)
    send('begin', { daily, rescue: fromBox, invite: invited ? invite : null }, ({ token }) => {
      setSession({
        daily,
        rescue: fromBox,
        token,
        invited,
        guest: invited ? pet : null,
        start: performance.now(),
      })
      setPanel('')
      setMode('care')
      setTool('foam')
      setTip('')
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
    const finishedAt = performance.now()
    setTip('')
    send('finish', { token, strokes }, (data) => {
      setSession({
        ...session,
        elapsed,
        resultDelay: Math.max(0, (pet.kind === 0 ? 2200 : 1150) - (performance.now() - finishedAt)),
      })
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
    if (id === 'yard') setMode(id)
    else if (id === 'room') {
      setPick({ category: 'room', item: home.room })
      setMode('studio')
    } else setPanel(id)
  }
  useLayoutEffect(() => {
    events.current = {
      departed,
      fed,
      revealed: () => setRevealing(false),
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
      .then(async ([data]) => {
        if (live && data.seen.length === 54 && !data.completed) {
          const claim = await write({ action: 'claim', day: data.day, revision: data.revision })
          data = { ...claim, invitation: data.invitation }
        }
        if (live) {
          if (data.achievement) showTip(data.achievement)
          setHome(data)
          setSlot(data.favorite)
          if (data.invitation) setMode('invitation')
          else if (startPark && data.pets.length) {
            setMode('yard')
            setPark(true)
          }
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
  }, [read, invite, write, startPark])
  useLayoutEffect(() => {
    if (!stage.current) return
    if (kind == null && !(home && box)) {
      stage.current.clear()
      return
    }
    const option = (id, defaultValue) => (pick?.category === id ? pick.item : defaultValue)
    stage.current.setup({
      room,
      mode: box ? (home.clean ? 'ready' : 'box') : sceneMode,
      ball,
      pet: kind == null ? null : { kind, coat, ears: earStyle, bow: option('bow', bow) },
      pets: home.pets,
      styles: { foam: home.foam, sponge: home.sponge, brush: home.brush },
      rugId: option('rug', decor.rug),
      toyId: option('toy', decor.toy),
    })
  }, [sceneMode, ball, box, kind, coat, earStyle, bow, home, pick, room, decor])
  useLayoutEffect(() => {
    stage.current?.update({
      reading: park || panel === 'album',
      leaving,
      sound,
      tool: care ? tool : 'hand',
    })
  })
  useLayoutEffect(() => {
    if (!freshResult) sparks.current.replaceChildren()
  }, [freshResult, mode])
  useEffect(() => {
    const tick = () => setClock(Date.now())
    tick()
    const id = setInterval(tick, 15000)
    return () => clearInterval(id)
  }, [])
  const minutes = Math.ceil(((home?.fed_until[slot] || 0) * 1000 - clock) / 60000)
  const daily = home && home.paid !== home.day
  return (
    <div className="paws" style={{ '--backdrop': backdrops[room] }}>
      <main
        inert={park}
        style={freshResult ? { '--result-delay': session.resultDelay + 'ms' } : undefined}
        className={care ? 'paw-wash' : freshResult ? 'paw-finished' : ''}
      >
        <canvas
          style={{
            visibility: pet || (home && box) ? 'visible' : 'hidden',
            pointerEvents: box || entering ? 'none' : undefined,
          }}
          ref={canvas}
          aria-label="Питомцы в 3D"
        />
        <div className="paw-sparks" aria-hidden="true" ref={sparks} />
        {care && tool === 'hand' && (
          <div className="paw-cursor" ref={cursorRef} hidden>
            <Art name={tool} size={49} />
          </div>
        )}
        {error ? (
          <section className="paw-sheet">
            <p>{error}</p>
            <button className="paw-cta" onClick={restart}>
              Открыть заново
            </button>
          </section>
        ) : !home ? (
          <span className="paw-load">Открываем домик…</span>
        ) : (
          <>
            {entering && (
              <div className="paw-wait" role="status">
                <span>
                  <PawPrint size={22} /> Выходим во двор…
                </span>
              </div>
            )}
            {yard && (
              <>
                <Weather sky={sky} />
                <button className="paw-cta park-launch" onClick={() => setPark(true)}>
                  <ScanLine size={20} /> AR-парк
                </button>
              </>
            )}
            {box && !pet && (
              <button aria-label="Посылка" className="paw-unwrap" disabled={busy} onClick={unwrap} />
            )}
            <header>
              {exit || mode !== 'home' ? (
                <button
                  className="paw-round"
                  disabled={leaving || busy}
                  aria-label="Назад"
                  onClick={mode === 'home' ? exit : reset}
                >
                  <ArrowLeft />
                </button>
              ) : null}
              <button className="paw-name" disabled={mode !== 'home' || busy} onClick={() => open('pets')}>
                <PawPrint size={21} fill="currentColor" />
                <b>
                  {box
                    ? 'Посылка'
                    : carrier
                      ? 'Переноска'
                      : yard
                        ? 'Во дворе'
                        : editing
                          ? 'Мой питомец'
                          : mode === 'studio'
                            ? 'Интерьер'
                            : care && rescue
                              ? 'Новый друг'
                              : pet.name}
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
                {pet && !box && !carrier && !entering && (
                  <button className="paw-round" aria-label="Фото" onClick={() => snap()}>
                    <Camera />
                  </button>
                )}
              </div>
            </header>
            {freshResult && (
              <div className="paw-praise" role="status" inert={!!photo}>
                <PetCard pet={pet} tiers={home.tiers} />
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
                {!box && (
                  <button className="paw-daily paw-invite" disabled={busy} onClick={() => prepare(false)}>
                    <UserPlus size={19} />
                    Пригласить
                  </button>
                )}
              </>
            )}
            {(box || mode === 'home') && (
              <footer>
                {box ? (
                  !pet ? (
                    <button className="paw-cta" disabled={busy} onClick={unwrap}>
                      Открыть коробку
                    </button>
                  ) : (
                    !revealing && (
                      <>
                        {home.clean && (
                          <div className="paw-tag">
                            <PetCard pet={pet} tiers={home.tiers} />
                          </div>
                        )}
                        {home.clean ? (
                          decision()
                        ) : (
                          <button className="paw-cta" disabled={busy} onClick={() => begin(false, true)}>
                            Почистить
                          </button>
                        )}
                      </>
                    )
                  )
                ) : (
                  <>
                    <button className="paw-parcel-link" onClick={parcel}>
                      <Package size={18} />
                      {delivery ? (home.clean ? delivery.name + ' ждёт' : 'К посылке') : 'Новая коробка'}
                    </button>
                    <div className="paw-row">
                      <button className="paw-cta" disabled={busy} onClick={() => begin(false)}>
                        <Art name="care" size={28} />
                        Почистить
                      </button>
                      <button
                        className="paw-feed"
                        disabled={busy}
                        onClick={() =>
                          minutes > 0
                            ? showTip('Можно покормить через ' + minutes + ' мин')
                            : send('feed', {}, () => setMode('meal'))
                        }
                      >
                        <Soup size={21} />
                        {minutes > 0 ? 'Сыт' : 'Кормить'}
                      </button>
                    </div>
                  </>
                )}
                {mode === 'home' && (
                  <Dock
                    items={box ? ['pets', 'shop', 'album'] : ['pets', 'room', 'shop', 'yard', 'album']}
                    select={open}
                  />
                )}
              </footer>
            )}
            {carrier && (
              <footer>
                <div className="paw-tag">
                  {pet.name}
                  <small>После отправки останется только фото в альбоме</small>
                </div>
                <div className="paw-row">
                  <button
                    className="paw-feed"
                    disabled={leaving || busy}
                    onClick={rescueCarrier ? parcel : reset}
                  >
                    Отмена
                  </button>
                  <button className="paw-cta" disabled={leaving || busy} onClick={() => setLeaving(true)}>
                    Отправить
                  </button>
                </div>
              </footer>
            )}
            {mode === 'invitation' && (
              <section className="paw-sheet paw-guest">
                <h2>{home.invitation.secret == null ? 'Приглашение в игру' : 'Лапки чистые!'}</h2>
                <p>
                  {pet.name} · {kinds[pet.kind]}
                  {home.invitation.secret != null && ' · ' + coats[pet.coat][0]}{' '}
                  {home.invitation.secret ? '♥' : ''}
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
              <footer className="paw-yard">
                <div role="group" aria-label="Мячики">
                  {balls.map(({ id, name }) => (
                    <button
                      key={id}
                      aria-label={name}
                      title={name}
                      aria-pressed={ball === id}
                      onClick={() => chooseBall(id)}
                    >
                      <Art name={id} size={38} />
                    </button>
                  ))}
                </div>
                <button className="paw-cta" onClick={reset} aria-label="В домик">
                  <House size={23} />
                </button>
              </footer>
            )}
            {care && (
              <>
                <section className="paw-progress">
                  <div className="paw-row">
                    <b>
                      {
                        { foam: '1/3 · Намылить', sponge: '2/3 · Смыть губкой', brush: '3/3 · Расчесать' }[
                          progress.stage
                        ]
                      }
                    </b>
                    <b>{progress.percent}%</b>
                  </div>
                  <div key={progress.stage} className="paw-track">
                    <div style={{ width: progress.percent + '%' }} />
                  </div>
                </section>
                <footer>
                  <div className="paw-controls">
                    <button onClick={() => showTip('Погладь ' + hints[pet.kind])}>
                      <Heart size={20} fill={progress.secret ? '#ef7270' : 'none'} />
                      {progress.secret ? 'Любовь' : 'Секрет'}
                    </button>
                    <button onClick={() => stage.current.turn()}>
                      <Rotate3D size={21} />
                      Повернуть
                    </button>
                  </div>
                  <Dock
                    items={['foam', 'sponge', 'brush', 'hand']}
                    stage={progress.stage}
                    styles={home}
                    active={tool}
                    select={(id) => {
                      setTool(id)
                      if (id === 'hand') showTip('Погладь ' + hints[pet.kind])
                    }}
                  />
                </footer>
              </>
            )}
            {editing && (
              <section className="paw-sheet paw-edit">
                <Editor
                  draft={draft}
                  setDraft={setDraft}
                  busy={busy}
                  onSave={() =>
                    send('save', { slot: draft.slot, name: draft.name }, () => choose(draft.slot))
                  }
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
            {panel === 'album' && (
              <Album home={home} stage={stage} close={reset} history={() => setPanel('history')} />
            )}
            {panel && panel !== 'album' && (
              <div
                inert={!!photo}
                className={'paw-modal ' + (panel === 'result' ? 'paw-result' : '')}
                onClick={reset}
              >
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
                            shop: 'Магазин',
                            history: 'История ухода',
                            daily: 'Гость дня',
                            result: pet?.name + ' · чистюля!',
                          }[panel]
                        }
                      </h2>
                      {panel === 'shop' && <span className="paw-wallet">{home.balance} 🐵</span>}
                      <button aria-label="Закрыть" onClick={reset}>
                        <X />
                      </button>
                    </div>
                  )}
                  {panel === 'shop' && (
                    <Shop
                      home={home}
                      labels={labels}
                      busy={busy}
                      apply={(fields) => send('decorate', fields)}
                    />
                  )}
                  {panel === 'pets' && (
                    <>
                      <button className="paw-add" onClick={parcel}>
                        <Package size={19} />
                        {delivery ? 'К посылке' : 'Новая коробка'} · {home.pets.length}/12
                      </button>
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
                          <button aria-label={'В переноску · ' + p.name} onClick={() => pack(false, i)}>
                            <Briefcase size={19} />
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
                  {panel === 'history' &&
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
                        {freshResult && !session.rescue && (
                          <button disabled={busy} onClick={() => begin(session.daily)}>
                            <RotateCcw size={17} />
                            Ещё раз
                          </button>
                        )}
                        {!session?.rescue && <button onClick={reset}>В домик</button>}
                      </div>
                      {freshResult && session.rescue && decision()}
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
      {park && (
        <Park pets={home.pets} ball={ball} close={() => setPark(false)} openBrowser={openBrowser} />
      )}
    </div>
  )
}
