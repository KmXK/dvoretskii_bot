import { useState } from 'react'
import { motion as Motion, useIsPresent, useMotionValue, usePresenceData, useReducedMotion, useTransform } from 'framer-motion'
import { Check, X } from 'lucide-react'
import { Cover } from './Art'

function swipe(offset) {
  if (Math.abs(offset.y) < 52 || Math.abs(offset.x) > Math.abs(offset.y)) return null
  return offset.y < 0 ? 'hit' : 'skip'
}

export default function WordCard({ room, pack, act, busy }) {
  const [intent, setIntent] = useState(null)
  const reduced = useReducedMotion()
  const present = useIsPresent()
  const nextHits = usePresenceData()
  const y = useMotionValue(0)
  const rotate = useTransform(y, [-160, 0, 160], [-6, 0, 6])
  const enabled = present && room.phase === 'play' && !busy
  const mark = present ? intent : nextHits > room.hits ? 'hit' : 'skip'

  return <Motion.div className="al-word" data-mark={mark} aria-hidden={!present}
    style={{ y, rotate: reduced ? 0 : rotate }}
    initial={reduced ? false : { scale: .94 }}
    animate={{ scale: 1 }} transition={{ type: 'spring', stiffness: 430, damping: 27 }}
    exit="discard" variants={{
      discard: hits => reduced ? { opacity: 0, transition: { duration: .08 } } : {
        y: (hits > room.hits ? -1 : 1) * Math.max(175, Math.abs(y.get()) + 95),
        opacity: [1, .95, 0], scale: .96, transition: { duration: .21, ease: 'easeOut' },
      },
    }}
    drag={enabled ? 'y' : false} dragConstraints={{ top: 0, bottom: 0 }}
    dragElastic={reduced ? .12 : .65} dragMomentum={false}
    dragTransition={{ bounceStiffness: 520, bounceDamping: 32 }}
    onDrag={(_, { offset }) => setIntent(swipe(offset))}
    onDragEnd={(event, { offset }) => {
      const action = swipe(offset)
      setIntent(null)
      if (enabled && action && event.type !== 'pointercancel') act(action)
    }}>
    <div className="al-row"><b>{pack?.title}</b>
      {mark ? <span className="al-stamp">
        {mark === 'hit' ? <Check /> : <X />}{mark === 'hit' ? '+1' : room.teams === 1 ? '0' : '−1'}
      </span> : <Cover id={room.source} />}
    </div>
    <strong lang="ru" className={room.word.length > 18 ? 'long' : ''}>{room.word}</strong>
    <div className="al-row"><b>Угадано · {room.hits}</b><b>Пропущено · {room.skips}</b></div>
  </Motion.div>
}
