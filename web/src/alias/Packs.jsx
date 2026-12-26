import Theme from '../party/Theme'
import { useState } from 'react'
import { Check, Pencil, Plus, Trash2 } from 'lucide-react'
import { useToast } from '../context/useToast'
import { Cover } from './Art'

export function Categories({ allPacks, picked, choose, disabled, action }) {
  const ids = Object.keys(allPacks).filter(id => id !== 'adult')
  const all = ids.every(id => picked.includes(id))
  return <>
    <div className="al-row al-section">
      <h2>Категории</h2>
      <div className="al-row">
        {!disabled && <button onClick={() => choose(all ? [] : ids)}>{all ? 'Снять все' : 'Все без 18+'}</button>}
        {action}
      </div>
    </div>
    <div className="al-categories">
      {Object.entries(allPacks).map(([id, pack]) => <button key={id}
        className="al-pack" data-id={id} disabled={disabled}
        aria-pressed={picked.includes(id)}
        onClick={() => choose(picked.includes(id) ? picked.filter(v => v !== id) : [...picked, id])}>
        <span className="al-cover-box"><Cover id={id} /></span>
        <span className="al-pack-info">
          <strong>{pack.title}</strong>
          <small className={pack.author ? 'al-author' : ''}>{pack.author ? 'От ' + pack.author : pack.description || 'Личный пак'}</small>
        </span>
        <span className="al-radio">{picked.includes(id) && <Check size={13} strokeWidth={4} />}</span>
      </button>)}
    </div>
  </>
}

function PackForm({ pack, save, cancel, saving }) {
  const [title, setTitle] = useState(pack?.title || '')
  const [hidden, setHidden] = useState(!!pack)
  const [raw, setRaw] = useState(pack?.words.join('\n') || '')
  const words = raw.split(/[,;\n]+/).map(x => x.trim().replace(/\s+/g, ' ')).filter(Boolean)
  const unique = new Set(words.map(w => w.toLowerCase().replaceAll('ё', 'е')))
  const warning = words.length !== unique.size ? 'Уберите повторяющиеся слова' :
    words.some(w => w.length > 60) ? 'На карточке помещается до 60 символов' :
    words.length > 500 ? 'Максимум 500 карточек' : ''
  return <form className="al-stack" onSubmit={e => { e.preventDefault(); save({ title, words }) }}>
    {!raw.trim() && <Theme game="alias" disabled={saving} apply={(cards, topic) => {
      setTitle(value => value || topic.slice(0, 32))
      setHidden(true)
      setRaw(value => value.trim() ? value : cards.join('\n'))
    }} />}
    <input required placeholder="Название пака" aria-label="Название пака" maxLength={32}
      value={title} onChange={e => setTitle(e.target.value)} />
    {hidden ? <div className="al-panel al-stack">
      <strong>Слов в паке · {words.length}</strong>
      <button type="button" className="al-alt" onClick={() => setHidden(false)}>Показать слова</button>
    </div> : <textarea rows={7} placeholder={'Слова и фразы через запятую или с новой строки'} aria-label="Карточки"
      value={raw} onChange={e => setRaw(e.target.value)} />}
    {(warning || words.length < 5) && <small>{warning || 'Минимум 5 карточек'}</small>}
    <button className="al-main" disabled={saving || !title.trim() || !!warning || words.length < 5}>{hidden ? 'Сохранить без просмотра' : 'Сохранить пак'}</button>
    <button type="button" onClick={cancel}>Отмена</button>
  </form>
}

export function Library({ packs, room, act, library, close, busy, host }) {
  const toast = useToast()
  const [edit, setEdit] = useState(null)
  const [saving, setSaving] = useState(false)
  const items = Object.entries(packs.library)
  async function change(body) {
    setSaving(true)
    if (await library(body)) {
      if (body.action === 'delete' && room?.local && room.selected.includes(body.id)) {
        await act('pick', { selected: room.selected.filter(i => i !== body.id) })
      }
      setEdit(null)
      toast.success(body.action === 'delete' ? 'Пак удалён' : 'Пак сохранён')
    }
    setSaving(false)
  }
  if (edit !== null) return <PackForm pack={packs.library[edit]} saving={saving} cancel={() => setEdit(null)}
    save={values => change({ ...values, action: 'save', id: edit || null })} />
  return <>
    {room && !room.local && <p>От каждого игрока — один пак на партию.</p>}
    {items.map(([id, p]) => <div key={id} className="al-panel">
      <div className="al-row">
        <strong>{p.title}</strong>
        <div className="al-row">
          <button disabled={saving} aria-label={'Изменить ' + p.title} onClick={() => setEdit(id)}><Pencil /></button>
          <button disabled={saving} aria-label={'Удалить ' + p.title} onClick={() => {
            if (window.confirm('Удалить пак «' + p.title + '»?')) change({ action: 'delete', id })
          }}><Trash2 /></button>
        </div>
      </div>
      {room?.phase === 'lobby' && <button className="al-alt" disabled={busy || saving}
        onClick={async () => {
          const selected = [...new Set([...room.selected, id])]
          if (await (room.local ? act('pick', { selected }) : act('offer', { id }))) close()
        }}>{host ? 'Добавить в игру' : 'Предложить в лобби'}</button>}
    </div>)}
    {room?.offers?.['offer-' + room.me] && <button onClick={async () => {
      if (await act('withdraw')) close()
    }}>Отозвать предложение</button>}
    <button className="al-main" disabled={items.length >= 20 || saving} onClick={() => setEdit('')}><Plus />Создать пак</button>
  </>
}
