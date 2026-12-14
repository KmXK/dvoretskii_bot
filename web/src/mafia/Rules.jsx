import { useState } from 'react'
import { ChevronDown, CircleHelp, ExternalLink, Moon, MoonStar, Sun, Trophy, Vote } from 'lucide-react'
import { Portrait, RoleInfo } from './Cards'

const chapters = [
  ['first', 'Подготовка и первая ночь', <MoonStar />],
  ['day', 'Утро и обсуждение', <Sun />],
  ['vote', 'Голосование и равенство голосов', <Vote />],
  ['night', 'Ночные ходы и их результаты', <Moon />],
  ['examples', 'Примеры за столом', <CircleHelp />],
]

export default function Rules({ rules }) {
  const [key, setKey] = useState('classic')
  const info = rules[key]
  const specials = info.cards.reduce((sum, c) => sum + c.count, 0)
  return (
    <div className="space-y-5">
      <div className="mf-presets">
        {Object.entries(rules).map(([id, variant]) => (
          <button key={id} type="button" aria-pressed={id === key} onClick={() => setKey(id)}>
            {variant.title}<span>{variant.size} игроков</span>
          </button>
        ))}
      </div>
      <section className="mf-box space-y-3">
        <h2>{info.summary}</h2>
        <p className="mf-line"><Moon />{info.order}</p>
        <p className="mf-line"><Trophy />{info.goal}</p>
      </section>
      <section key={key} className="mf-guide mf-box">
        {chapters.map(([id, title, icon]) => (
          <details key={id}>
            <summary className="mf-line">
              {icon}<span className="flex-1">{title}</span><ChevronDown />
            </summary>
            <ol>
              {info[id].map(step => <li key={step}>{step}</li>)}
            </ol>
          </details>
        ))}
        {key === 'sport' && (
          <a className="mf-line mf-gold" href="https://fiim.world/fiim-rules" target="_blank" rel="noreferrer">
            <ExternalLink />Турнирные правила ФИИМ
          </a>
        )}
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
