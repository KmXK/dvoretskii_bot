import { useEffect, useRef, useState } from 'react'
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
          ? 'До первого отбоя карту того же достоинства можно перевести обратно.'
          : 'Подкидывать можно по достоинству любой карты на столе.'}
      </p>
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
        45 секунд на ход.{' '}
        {stake
          ? 'Победителю ' + 2 * stake + ' 🐵. При ничьей ставки возвращаются.'
          : 'Без риска для баланса.'}
      </p>
      <div className="dk-options">
        <button
          className="dk-main"
          onClick={() => send('create', { bot: true, stake, transfer })}
        >
          С ботом
        </button>
        <button onClick={() => send('create', { stake, transfer })}>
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
            {t.host} · {mode(t.transfer)}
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

function Match({ r, send }) {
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
              if (window.confirm('Сдаться и проиграть партию?')) send('leave')
            }}
          >
            Сдаться
          </button>
        )}
      </div>
      <div className="dk-enemy">
        {r.opponent} · {r.count}
        <div>
          {Array.from({ length: Math.min(10, r.count) }, (_, i) => (
            <Card key={i} back />
          ))}
        </div>
      </div>
      <div className="dk-field">
        <div className="dk-stock">
          {r.bottom ? <Card c={r.bottom} /> : r.trump}
          <small>Колода · {r.deck}</small>
        </div>
        <AnimatePresence mode="popLayout">
          <Motion.div
            key={r.round}
            className="dk-pairs"
            exit={{
              y: r.taking ? (r.attacking ? -150 : 150) : 0,
              x: r.taking ? 0 : 220,
              rotate: 12,
              opacity: 0,
            }}
            transition={{ duration: 0.38 }}
          >
            {!r.table.length && <span>Раздача {r.round}</span>}
            {r.table.map(([a, b]) => (
              <div key={a}>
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
              ? (r.result === 'win' ? '+' : '−') + r.stake + ' 🐵'
              : ''}
          </h2>
          <p>{r.reason}</p>
          <button className="dk-main" onClick={() => send('leave')}>
            К столам
          </button>
        </div>
      ) : (
        <>
          <div className="dk-info">
            {r.collecting && !r.taking
              ? 'Бито'
              : r.collecting && r.attacking
                ? 'Соперник берёт'
                : active
                  ? r.attacking
                    ? r.taking
                      ? 'Соперник берёт'
                      : r.table.length
                        ? 'Подкидывайте'
                        : 'Ваш ход'
                    : 'Отбивайтесь'
                  : r.taking
                    ? 'Вы берёте'
                    : 'Ход соперника'}
            {!r.collecting && (active || !r.bot) && (
              <Clock key={r.version} seconds={r.seconds} />
            )}
            {r.moves.includes('pass') && (
              <button className="dk-main" onClick={() => play('pass')}>
                {r.taking ? 'Готово' : 'Бито'}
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
            {r.hand.map((c, i) => {
              const moves = options(c)
              return (
                <button
                  key={c}
                  aria-label={face(c)}
                  disabled={!moves.length}
                  onClick={() =>
                    moves.length === 1
                      ? play(moves[0])
                      : select({ card: c, version: r.version })
                  }
                >
                  <Card
                    c={c}
                    initial={{ y: 65, opacity: 0 }}
                    animate={{
                      y: choices.length && choice.card === c ? -14 : 0,
                      opacity: 1,
                      rotate: (i - (r.hand.length - 1) / 2) * 0.85,
                    }}
                  />
                </button>
              )
            })}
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
            <h2>Ждём соперника</h2>
            <p>
              {mode(r.transfer)} · {price(r.stake)} ·{' '}
              <Clock seconds={r.seconds} />
            </p>
            <button onClick={() => send('leave')}>Закрыть стол</button>
          </div>
        ) : (
          <Match key={r.id} r={r} send={send} />
        )}
      </section>
    </MotionConfig>
  )
}
