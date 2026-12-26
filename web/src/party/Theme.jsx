import { useState } from 'react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'

export default function Theme({ game, apply, disabled }) {
  const [topic, setTopic] = useState('')
  const [pending, setPending] = useState(false)
  const toast = useToast()
  async function generate() {
    setPending(true)
    try {
      const { cards } = await api.post('/api/' + game + '/theme', { topic })
      await apply(cards, topic.trim())
    } catch (error) {
      toast.error(error.status ? error.message : 'Для генерации нужна сеть')
    } finally {
      setPending(false)
    }
  }
  return <div className={game === 'spy' ? 'spy-stack' : 'al-stack'}>
    <input placeholder="Тема для ИИ, например космос" aria-label="Тема для ИИ" maxLength={100}
      value={topic} disabled={pending} onChange={e => setTopic(e.target.value)} />
    <button className={game === 'spy' ? 'spy-alt' : 'al-alt'} type="button"
      disabled={disabled || pending || !topic.trim()} onClick={generate}>
      {pending ? 'Генерирую…' : game === 'spy' ? 'Создать локации с ИИ' : 'Заполнить пак с ИИ'}
    </button>
  </div>
}
