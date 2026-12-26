import { useState } from 'react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'

export default function Theme({ game, apply, disabled }) {
  const [topic, setTopic] = useState('')
  const spy = game === 'spy'
  const [count, setCount] = useState(spy ? '24' : '300')
  const size = Number(count)
  const valid = Number.isInteger(size) && size >= 5 && size <= 500
  const [pending, setPending] = useState(false)
  const toast = useToast()
  async function generate() {
    setPending(true)
    try {
      const { cards } = await api.post('/api/' + game + '/theme', { topic, count: size })
      await apply(cards, topic.trim())
    } catch (error) {
      toast.error(error.status ? error.message : 'Для генерации нужна сеть')
    } finally {
      setPending(false)
    }
  }
  return <div className={spy ? 'spy-stack' : 'al-stack'}>
    <input placeholder="Тема для ИИ, например космос" aria-label="Тема для ИИ" maxLength={100}
      value={topic} disabled={pending} onChange={e => setTopic(e.target.value)} />
    <label className={spy ? 'spy-row' : 'al-row'}>
      {spy ? 'Локаций' : 'Слов'}
      <input type="number" inputMode="numeric" min={5} max={500} step={1} style={{ maxWidth: 105 }}
        value={count} disabled={pending} onChange={e => setCount(e.target.value)} />
    </label>
    {!valid && <small>Укажите целое число от 5 до 500</small>}
    <button className={spy ? 'spy-alt' : 'al-alt'} type="button"
      disabled={!valid || disabled || pending || !topic.trim()} onClick={generate}>
      {pending ? 'Генерирую…' : spy ? 'Создать локации с ИИ' : 'Заполнить пак с ИИ'}
    </button>
  </div>
}
