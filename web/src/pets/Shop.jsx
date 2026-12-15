import { useState } from 'react'
import { Check } from 'lucide-react'
import Art from './icons'
import { toolStyle } from './toolStyles'

export default function Shop({ home, labels, busy, apply }) {
  const [category, setCategory] = useState('foam')
  const [item, setItem] = useState(home.foam)
  const prices = home.prices[category]
  const priceFor = (id) => (home.owned.includes(category + id) ? 0 : prices[id])
  const price = priceFor(item)
  const equipped = home[category] === item
  const style = toolStyle(category, item)
  return (
    <div className="paw-shop">
      <div className="paw-tools">
        {['foam', 'sponge', 'brush'].map((id) => (
          <button
            key={id}
            aria-pressed={category === id}
            onClick={() => {
              setCategory(id)
              setItem(home[id])
            }}
          >
            {labels[id]}
          </button>
        ))}
      </div>
      <div className="paw-preview" style={{ '--tint': style.light }}>
        <Art key={category + item} name={category} variant={item} size={112} />
        <strong>{style.name}</strong>
      </div>
      <div className="paw-variants">
        {prices.map((_, id) => (
          <button
            key={id}
            aria-label={toolStyle(category, id).name}
            aria-pressed={item === id}
            onClick={() => setItem(id)}
          >
            <Art name={category} variant={id} size={46} />
            <span>
              {home[category] === id ? (
                <Check size={16} />
              ) : priceFor(id) ? (
                priceFor(id) + ' 🐵'
              ) : (
                'В наличии'
              )}
            </span>
          </button>
        ))}
      </div>
      <button
        className="paw-cta"
        disabled={busy || equipped || price > home.balance}
        onClick={() => apply({ category, item, price })}
      >
        {equipped
          ? 'Выбрано'
          : !price
            ? 'Выбрать'
            : price > home.balance
              ? 'Не хватает ' + (price - home.balance) + ' 🐵'
              : 'Купить за ' + price + ' 🐵'}
      </button>
    </div>
  )
}
