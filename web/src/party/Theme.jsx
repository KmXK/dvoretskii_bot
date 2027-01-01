import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'

export default function Theme({ game, apply, disabled }) {
  const [topic, setTopic] = useState('')
  const spy = game === 'spy'
  const [count, setCount] = useState(spy ? '24' : '300')
  const size = Number(count)
  const valid = Number.isInteger(size) && size >= 5 && size <= 500
  const [pending, setPending] = useState(false)
  const alias = game === 'alias'
  const generation = useRef(null)
  const [draft, setDraft] = useState([])
  const [failure, setFailure] = useState('')
  const [seconds, setSeconds] = useState(0)
  const active = useRef(null)
  useEffect(() => () => active.current?.abort(), [])
  useEffect(() => {
    if (!pending || !alias) return
    const timer = setInterval(() => setSeconds(value => value + 1), 1000)
    return () => clearInterval(timer)
  }, [pending, alias])
  function reset() {
    generation.current = null
    setDraft([])
    setFailure('')
  }
  const toast = useToast()
  async function generate() {
    setPending(true)
    setSeconds(0)
    setFailure('')
    const controller = new AbortController()
    active.current = controller
    try {
      if (alias) {
        generation.current ??= crypto.getRandomValues(new Uint32Array(2)).join('-')
        let previous = draft
        for (let i = 0; i < Math.ceil(size / 100) + 2; i++) {
          const { cards } = await api.post('/api/alias/theme',
            { topic, count: size, batch: true, generation: generation.current, previous }, controller.signal)
          if (controller.signal.aborted) return
          if (cards.length === size) return await apply(cards, topic.trim())
          setDraft(cards)
          previous = cards
        }
        setFailure('Не хватило уникальных названий.')
        return
      }
      const { cards } = await api.post('/api/' + game + '/theme', { topic, count: size })
      await apply(cards, topic.trim())
    } catch (error) {
      if (controller.signal.aborted) return
      if (alias) {
        setFailure(error.status ? error.message : 'Соединение прервалось.')
        return
      }
      toast.error(error.status ? error.message : 'Для генерации нужна сеть')
    } finally {
      setPending(false)
    }
  }
  return <div className={spy ? 'spy-stack' : 'al-stack'}>
    <input placeholder="Тема для ИИ, например космос" aria-label="Тема для ИИ" maxLength={100}
      value={topic} disabled={pending} onChange={e => { reset(); setTopic(e.target.value) }} />
    <label className={spy ? 'spy-row' : 'al-row'}>
      {spy ? 'Локаций' : 'Слов'}
      <input type="number" inputMode="numeric" min={5} max={500} step={1} style={{ maxWidth: 105 }}
        value={count} disabled={pending} onChange={e => { reset(); setCount(e.target.value) }} />
    </label>
    {alias && (pending || failure) && <div className="al-generation">
      <div className="al-row">
        <span className="al-generation-cards" aria-hidden="true"><i /><i /><i>✦</i></span>
        <div className="al-generation-label" role="status">
          <strong>{pending ? 'Ищу и проверяю…' : 'Генерация остановлена'}</strong>
          <span>Готово {draft.length} из {size}</span>
        </div>
        {pending && <b>{seconds} с</b>}
      </div>
      <div className="al-generation-track" role="progressbar" aria-label="Готово карточек"
        aria-valuenow={draft.length} aria-valuemin={0} aria-valuemax={size}>
        <div style={{ width: `${100 * draft.length / size}%` }} />
      </div>
      {failure && <span role="alert">{failure}</span>}
    </div>}
    {!pending && draft.length >= 5 && <button type="button" className="al-alt"
      onClick={() => apply(draft, topic.trim())}>Взять готовые ({draft.length})</button>}
    {!valid && <small>Укажите целое число от 5 до 500</small>}
    {!(alias && pending) && <button className={spy ? 'spy-alt' : 'al-alt'} type="button"
      disabled={!valid || disabled || pending || !topic.trim()} onClick={generate}>
      {pending ? 'Генерирую…' : draft.length ? 'Продолжить' : spy ? 'Создать локации с ИИ' : 'Заполнить пак с ИИ'}
    </button>}
  </div>
}
