import { motion as Motion } from 'framer-motion'
import './macao.css'

const suits = { h: '♥', d: '♦', s: '♠', c: '♣' }

function Lantern({ x, y }) {
  return (
    <g transform={`translate(${x} ${y})`} stroke="#e9b569" strokeWidth=".8">
      <path d="M0 -90V-21M0 20V37m-2 -10v10m4 -10v10" />
      <ellipse rx="15" ry="19" fill="#961622" />
      <ellipse rx="9" ry="19" fill="#cb312c" />
      <ellipse rx="4" ry="19" fill="#f36439" />
      <path d="M-7 -19h14M-7 19h14" strokeWidth="4" />
    </g>
  )
}

export function MacaoTitle({ title, balance, lobby = true }) {
  return (
    <header className={`mc-title ${lobby ? '' : 'mc-compact'}`}>
      {lobby && (
        <svg viewBox="0 0 440 150" aria-hidden="true">
          {[1, -1].map((side) => (
            <g
              key={side}
              transform={side === 1 ? '' : 'translate(440 0) scale(-1 1)'}
            >
              <g className="mc-lights">
                <Lantern x={30} y={45} />
                <Lantern x={67} y={14} />
              </g>
              <g stroke="#c49251" fill="none" strokeWidth=".8">
                <path d="M0 114Q50 68 108 118T220 121M0 118Q56 90 107 123T220 125" />
                <path d="M0 135H160L170 125H202L220 140M0 140H162L172 130H200L220 145" />
                {Array.from({ length: 10 }, (_, i) => (
                  <path key={i} d={`M${i * 13} 132q18 ${-64 + i * 6} 36 0`} />
                ))}
              </g>
            </g>
          ))}
          <g transform="translate(220 124)" stroke="#ffda91" fill="#8d1d25">
            {[-60, -30, 0, 30, 60].map((angle) => (
              <path
                key={angle}
                transform={`rotate(${angle})`}
                d="M0 0Q-12 -12 0 -29Q12 -12 0 0Z"
              />
            ))}
          </g>
        </svg>
      )}
      <div className="mc-wordmark">◆ MACAO ◆</div>
      <h1>{title}</h1>
      {Number.isFinite(balance) && (
        <span className="mc-balance">{balance} 🐵</span>
      )}
    </header>
  )
}

export function CardFace({ rank, suit }) {
  const symbol = suits[suit] || suit
  return (
    <span className="mc-face" data-red={'♥♦'.includes(symbol)}>
      <b>
        {rank}
        <br />
        {symbol}
      </b>
      <i>{symbol}</i>
    </span>
  )
}

// Keep the back mounted on reveal. Only a new hand or card slot should replay the deal.
export function MacaoCard({ rank, suit, small, hidden, delay = 0 }) {
  const down = hidden || suit === '?' || rank === '?'
  return (
    <Motion.span
      className={`mc-card ${small ? 'mc-small' : ''}`}
      initial={{ x: 54, y: -64, rotate: 17, scale: 0.68, opacity: 0 }}
      animate={{ x: 0, y: 0, rotate: 0, scale: 1, opacity: 1 }}
      exit={{ y: -30, scale: 0.75, opacity: 0 }}
      transition={{ duration: 0.36, delay, ease: [0.18, 0.76, 0.22, 1] }}
    >
      <Motion.span
        className="mc-flip"
        initial={{ rotateY: 180 }}
        animate={{ rotateY: down ? 180 : 0 }}
        transition={{ duration: 0.38, delay: down ? 0 : delay + 0.1 }}
      >
        {!down && <CardFace rank={rank} suit={suit} />}
        <span
          className="mc-back"
          aria-hidden={!down}
          aria-label="Закрытая карта"
        />
      </Motion.span>
    </Motion.span>
  )
}
