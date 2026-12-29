import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { AnimatePresence, motion as Motion, MotionConfig } from 'framer-motion'
import confetti from 'canvas-confetti'
import './durak.css'

const mode = (transfer) => (transfer ? 'Переводной' : 'Подкидной')
const price = (n) => (n ? n + ' 🐵' : 'Без ставки')
const face = (c) => c.replace('X', '10')

function Card({ c, back, ...props }) {
  return (
    <Motion.span
      layoutId={back ? undefined : c}
      className={
        'dk-card ' + (back ? 'dk-back' : '♥♦'.includes(c[1]) ? 'dk-red' : '')
      }
      transition={{ type: 'spring', damping: 24, stiffness: 280 }}
      {...props}
    >
      {!back && (
        <>
          <b>
            {face(c)[0] === '1' ? '10' : c[0]}
            <br />
            {c[1]}
          </b>
          <i>{c[1]}</i>
        </>
      )}
    </Motion.span>
  )
}

function Lobby({ tables, send, balance }) {
  const [transfer, choose] = useState(false)
  const [seats, setSeats] = useState(2)
  const [stake, bet] = useState(0)
  return (
    <>
      <div className="dk-art">
        {['J♠', 'Q♥', 'K♣', 'A♦'].map((c, i) => (
          <Card
            key={c}
            c={c}
            initial={{ y: 80, rotate: 0 }}
            animate={{ y: Math.abs(1.5 - i) * 10, rotate: (i - 1.5) * 15 }}
          />
        ))}
      </div>
      <div className="dk-options">
        {[false, true].map((v) => (
          <button
            key={String(v)}
            aria-pressed={transfer === v}
            onClick={() => choose(v)}
          >
            {mode(v)}
          </button>
        ))}
      </div>
      <p>
        {transfer
          ? 'До первого отбоя карту того же достоинства можно перевести следующему игроку.'
          : 'Подкидывать можно по достоинству любой карты на столе.'}
      </p>
      <h3>Мест за столом</h3>
      <div className="dk-options">
        {[2, 3, 4, 5, 6].map((n) => (
          <button
            key={n}
            aria-pressed={seats === n}
            onClick={() => setSeats(n)}
          >
            {n}
          </button>
        ))}
      </div>
      <h3>Ставка с игрока</h3>
      <div className="dk-options">
        {[0, 5, 10, 25, 50].map((n) => (
          <button
            key={n}
            disabled={n > balance}
            aria-pressed={stake === n}
            onClick={() => bet(n)}
          >
            {n || 'Без'}
          </button>
        ))}
      </div>
      <p>
        {seats > 2
          ? 'Первый без карт после добора побеждает. Через 45 с ходит бот. '
          : '45 секунд на ход. '}
        {stake
          ? 'Победителю ' +
            seats * stake +
            ' 🐵. При ничьей ставки возвращаются.'
          : 'Без риска для баланса.'}
      </p>
      <div className="dk-options">
        <button
          className="dk-main"
          onClick={() => send('create', { bot: true, stake, transfer, seats })}
        >
          {seats === 2 ? 'С ботом' : 'С ботами'}
        </button>
        <button onClick={() => send('create', { stake, transfer, seats })}>
          Создать стол
        </button>
      </div>
      <h3>Открытые столы · {tables.length}</h3>
      {tables.map((t) => (
        <button
          className="dk-row"
          key={t.id}
          disabled={t.stake > balance}
          onClick={() => send('join', { id: t.id })}
        >
          <span>
            {t.host} · {t.occupied}/{t.seats} · {mode(t.transfer)}
          </span>{' '}
          Сесть · {price(t.stake)}
        </button>
      ))}
    </>
  )
}

function Clock({ seconds }) {
  const [left, set] = useState(Math.ceil(seconds))
  useEffect(() => {
    const end = Date.now() + seconds * 1000
    const timer = setInterval(
      () => set(Math.max(0, Math.ceil((end - Date.now()) / 1000))),
      250,
    )
    return () => clearInterval(timer)
  }, [seconds])
  return (
    <strong style={{ color: left <= 10 ? '#ffa88f' : '#ffe19a' }}>
      {left} с
    </strong>
  )
}

// Measure the actual deck and seat positions so the deal also works on narrow phones.
function Deal({ children, ...position }) {
  const initial = useRef(position)
  const ref = useRef(null)
  useLayoutEffect(() => {
    const { index, seat, seats, opening } = initial.current
    const node = ref.current
    const stock = node.closest('.dk').querySelector('.dk-stock')
    if (!stock || window.matchMedia('(prefers-reduced-motion: reduce)').matches)
      return
    const from = stock.getBoundingClientRect(),
      to = node.getBoundingClientRect()
    const x = from.left + from.width / 2 - to.left - to.width / 2
    const y = from.top + from.height / 2 - to.top - to.height / 2
    const animation = node.animate(
      [
        {
          transform: `translate(${x}px,${y}px) rotate(-35deg) scale(.65)`,
          opacity: 0,
        },
        { opacity: 1, offset: 0.12 },
        { transform: 'translate(0,0) rotate(0) scale(1)', opacity: 1 },
      ],
      {
        duration: 420,
        delay: opening
          ? ((index * seats + seat) * 240) / seats
          : Math.min(index, 8) * 35,
        easing: 'cubic-bezier(.22,.74,.22,1)',
        fill: 'backwards',
      },
    )
    return () => animation.cancel()
  }, []) // Run once for each newly dealt card.
  return (
    <span ref={ref} className="dk-deal">
      {children}
    </span>
  )
}

function Opponents({ r }) {
  return (
    <div className="dk-seats">
      {Array.from({ length: r.seats - 1 }, (_, n) => {
        const i = (r.me + n + 1) % r.seats
        return (
          <div
            className="dk-enemy"
            key={i}
            data-active={r.turn === i && !r.collecting}
          >
            <strong>{r.names[i].replace(/^Бот /, '')}</strong>
            <div>
              {Array.from({ length: Math.min(6, r.counts[i]) }, (_, j) => (
                <Deal
                  key={j}
                  index={j}
                  seat={n + 1}
                  seats={r.seats}
                  opening={r.version === 1}
                >
                  <Card
                    back
                    animate={{
                      rotate: (j - (Math.min(6, r.counts[i]) - 1) / 2) * 5,
                    }}
                  />
                </Deal>
              ))}
            </div>
            <small>
              {r.counts[i]}{' '}
              {i === r.defender
                ? r.taking
                  ? '· Берёт'
                  : '· Защита'
                : r.turn === i
                  ? '· Ход'
                  : ''}
            </small>
          </div>
        )
      })}
    </div>
  )
}

function HandCard({ c, index, r, moves, play, select, selected, dragging }) {
  const start = useRef(null)
  const moved = useRef(false)
  const choose = () =>
    moves.length === 1
      ? play(moves[0])
      : select({ card: c, version: r.version })
  function down(e) {
    if (!e.isPrimary || e.button !== 0) return
    moved.current = false
    start.current = { x: e.clientX, y: e.clientY, version: r.version }
    e.currentTarget.setPointerCapture(e.pointerId)
  }
  function move(e) {
    if (!start.current || !e.isPrimary) return
    const x = e.clientX - start.current.x,
      y = e.clientY - start.current.y
    if (!moved.current && Math.hypot(x, y) < 6) return
    moved.current = true
    dragging(c)
    const el = e.currentTarget
    el.classList.add('dk-moving')
    el.style.transform = `translate3d(${x}px,${y}px,0) rotate(5deg)`
  }
  function end(e) {
    if (!start.current || !e.isPrimary) return
    const el = e.currentTarget
    const valid = start.current.version === r.version
    start.current = null
    if (!moved.current) return
    const field = el.closest('.dk').querySelector('.dk-field')
    const hit = document.elementFromPoint(e.clientX, e.clientY)
    el.classList.remove('dk-moving')
    el.style.transform = ''
    dragging(null)
    if (!valid || e.type !== 'pointerup' || !field.contains(hit)) return
    const target = hit.closest('[data-target]')?.dataset.target
    if (target !== undefined && moves.includes(c + ':' + target))
      play(c + ':' + target)
    else if (moves.includes(c)) play(c)
    else if (target === undefined) choose()
  }
  return (
    <button
      aria-label={face(c)}
      disabled={!moves.length}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={end}
      onPointerCancel={end}
      onLostPointerCapture={end}
      onClick={(e) => {
        if (!e.detail || !moved.current) choose()
      }}
    >
      <Deal index={index} seat={0} seats={r.seats} opening={r.version === 1}>
        <Card
          c={c}
          animate={{
            y: selected ? -14 : 0,
            rotate: (index - (r.hand.length - 1) / 2) * 0.85,
          }}
        />
      </Deal>
    </button>
  )
}

function status(r) {
  if (r.taking)
    return r.defender === r.me ? 'Вы берёте' : r.names[r.defender] + ' берёт'
  if (r.collecting) return 'Бито'
  if (r.turn !== r.me) return 'Ход · ' + r.names[r.turn]
  if (!r.attacking) return 'Отбивайтесь'
  return r.table.length ? 'Подкидывайте' : 'Ваш ход'
}

function Match({ r, send }) {
  const [drag, dragging] = useState(null)
  const [choice, select] = useState(null)
  const play = (move) => send('play', { move })
  const options = (c) => r.moves.filter((m) => m.startsWith(c))
  const choices = choice?.version === r.version ? options(choice.card) : []
  const active = r.moves.length > 0
  useEffect(() => {
    if (r.result === 'win')
      confetti({ particleCount: 85, spread: 85, disableForReducedMotion: true })
    if (active) window.Telegram?.WebApp?.HapticFeedback?.impactOccurred('light')
  }, [active, r.result])
  return (
    <>
      <div className="dk-info">
        {mode(r.transfer)} · {price(r.stake)}
        {!r.result && (
          <button
            onClick={() => {
              if (
                window.confirm(
                  r.seats > 2
                    ? 'Ваше место займёт бот. Ставка не вернётся.'
                    : 'Сдаться и проиграть партию?',
                )
              )
                send('leave')
            }}
          >
            Сдаться
          </button>
        )}
      </div>
      <Opponents r={r} />
      <div className="dk-field" data-drop={!!drag}>
        {drag && options(drag).includes(drag + ':send') && (
          <span className="dk-send" data-target="send">
            Перевести →
          </span>
        )}
        <div className="dk-stock">
          {r.version === 1 && (
            <Motion.span
              className="dk-stack"
              initial={{ opacity: 1 }}
              animate={{ opacity: 0 }}
              transition={{ delay: 1.45, duration: 0.25 }}
            >
              <Card back />
            </Motion.span>
          )}
          {r.bottom ? <Card c={r.bottom} /> : r.trump}
          <small>{r.deck ? 'Колода · ' + r.deck : 'Козырь'}</small>
        </div>
        <AnimatePresence mode="popLayout">
          <Motion.div
            key={r.round}
            className="dk-pairs"
            exit={{
              y: r.taking ? (r.defender !== r.me ? -150 : 150) : 0,
              x: r.taking ? 0 : 220,
              rotate: 12,
              opacity: 0,
            }}
            transition={{ duration: 0.38 }}
          >
            {!r.table.length && <span>Раздача {r.round}</span>}
            {r.table.map(([a, b], j) => (
              <div
                key={a}
                data-target={j}
                data-cover={!!drag && options(drag).includes(drag + ':' + j)}
              >
                <Card
                  c={a}
                  initial={{ y: -110, rotate: -16, opacity: 0 }}
                  animate={{ y: 0, rotate: -5, opacity: 1 }}
                />
                {b && (
                  <Card
                    c={b}
                    initial={{ y: -110, opacity: 0 }}
                    animate={{ y: 0, rotate: 7, opacity: 1 }}
                  />
                )}
              </div>
            ))}
          </Motion.div>
        </AnimatePresence>
      </div>
      {r.result ? (
        <div className="dk-result">
          <h2>
            {{ win: 'Победа!', loss: 'Вы проиграли', draw: 'Ничья' }[r.result]}{' '}
            {r.stake && r.result !== 'draw'
              ? (r.result === 'win'
                  ? '+' + (r.seats - 1) * r.stake
                  : '−' + r.stake) + ' 🐵'
              : ''}
          </h2>
          <p>
            {r.winner && r.result === 'loss'
              ? 'Победитель · ' + r.winner
              : r.reason}
          </p>
          <button className="dk-main" onClick={() => send('leave')}>
            К столам
          </button>
        </div>
      ) : (
        <>
          <div className="dk-info">
            <Motion.span
              key={r.version}
              initial={{ opacity: 0, y: 5 }}
              animate={{ opacity: 1, y: 0 }}
            >
              {status(r)}
            </Motion.span>
            {!r.collecting && (active || !r.bot) && (
              <Clock key={r.version} seconds={r.seconds} />
            )}
            {r.moves.includes('pass') && (
              <button className="dk-main" onClick={() => play('pass')}>
                {r.seats > 2 ? 'Пас' : r.taking ? 'Готово' : 'Бито'}
              </button>
            )}
            {r.moves.includes('take') && (
              <button onClick={() => play('take')}>Беру</button>
            )}
          </div>
          {!!choices.length && (
            <div className="dk-options">
              {choices.map((m) => (
                <button key={m} onClick={() => play(m)}>
                  {m.endsWith('send')
                    ? 'Перевести'
                    : 'Побить ' + face(r.table[m.split(':')[1]][0])}
                </button>
              ))}
            </div>
          )}
          <div className="dk-hand">
            {r.hand.map((c, i) => (
              <HandCard
                key={c}
                c={c}
                index={i}
                r={r}
                moves={options(c)}
                play={play}
                select={select}
                selected={!!choices.length && choice.card === c}
                dragging={dragging}
              />
            ))}
          </div>
        </>
      )}
    </>
  )
}

export default function DurakPage() {
  const socket = useRef(null)
  const [state, set] = useState(null)
  const [error, warn] = useState('')
  useEffect(() => {
    let stopped = false,
      timer
    function connect() {
      const ws = new WebSocket(
        (location.protocol === 'https:' ? 'wss://' : 'ws://') +
          location.host +
          '/ws/durak',
      )
      socket.current = ws
      ws.onmessage = (e) => {
        const data = JSON.parse(e.data)
        if (data.error) return warn(data.error)
        set(data)
        warn('')
      }
      ws.onclose = () => {
        if (!stopped) {
          warn('Восстанавливаем соединение…')
          timer = setTimeout(connect, 1800)
        }
      }
    }
    connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      socket.current.close()
    }
  }, [])
  const r = state?.room
  function send(action, extra) {
    if (socket.current.readyState === 1)
      socket.current.send(
        JSON.stringify({ action, id: r?.id, version: r?.version, ...extra }),
      )
  }
  return (
    <MotionConfig reducedMotion="user">
      <section className="dk">
        <header>
          <h2>Дурак</h2>
          {state && <strong>{state.balance} 🐵</strong>}
        </header>
        {error && <p role="alert">{error}</p>}
        {!state ? (
          'Подключение…'
        ) : !r ? (
          <Lobby {...state} send={send} />
        ) : !r.version ? (
          <div className="dk-result">
            <h2>
              За столом {r.occupied} из {r.seats}
            </h2>
            <p>{r.names.join(' · ')}</p>
            <p>
              {mode(r.transfer)} · {price(r.stake)} ·{' '}
              <Clock seconds={r.seconds} />
            </p>
            {r.me === 0 && (
              <button className="dk-main" onClick={() => send('fill')}>
                Дополнить ботами
              </button>
            )}
            <button onClick={() => send('leave')}>Выйти</button>
          </div>
        ) : (
          <Match key={r.id} r={r} send={send} />
        )}
      </section>
    </MotionConfig>
  )
}
