import { useState } from 'react'
import { Moon, Sun, Trophy } from 'lucide-react'
import { Portrait, RoleInfo } from './Cards'

export function Presets({ rules, selected, onSelect, busy }) {
  return (
    <div className="mf-presets">
      {Object.entries(rules).map(([key, info]) => (
        <button key={key} type="button" disabled={busy} aria-pressed={key === selected} onClick={() => onSelect(key)}>
          {info.title}<span>{info.size} игроков</span>
        </button>
      ))}
    </div>
  )
}

export default function Rules({ rules, preset }) {
  const [key, setKey] = useState(preset || 'classic')
  const info = rules[key]
  const specials = info.cards.reduce((sum, c) => sum + c.count, 0)
  return (
    <div className="space-y-5">
      <Presets rules={rules} selected={key} onSelect={setKey} />
      <section className="mf-box space-y-3">
        <h2>{info.summary}</h2>
        <p className="mf-line"><Moon />{info.order}</p>
        <p className="mf-line"><Sun />Днём обсудите события ночи и проголосуйте. Игрок с большинством голосов покидает стол.</p>
        <p className="mf-line"><Trophy />{info.goal}</p>
      </section>
      <h2>Роли за столом</h2>
      <div className="mf-rules">
        {info.cards.filter(c => c.count || c.art === 1).map(card => (
          <RoleInfo card={card} key={card.name} className="mf-box flex items-start gap-3 text-left">
            <Portrait {...card} />
            <span><b>{card.name} <span className="mf-gold">× {card.count || info.size - specials}</span></b>
              <span className="block mf-muted mt-1">{card.text}</span>
            </span>
          </RoleInfo>
        ))}
      </div>
    </div>
  )
}
