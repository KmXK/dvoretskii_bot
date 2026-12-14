import { useState } from 'react'
import { Check, Pencil, Plus, Trash2 } from 'lucide-react'
import { useToast } from '../context/useToast'
import { Cover } from './Art'

function countLabel(n) {
  if (n % 100 >= 11 && n % 100 <= 14) return n + ' карточек'
  if (n % 10 === 1) return n + ' карточка'
  if ([2, 3, 4].includes(n % 10)) return n + ' карточки'
  return n + ' карточек'
}

export function Categories({ allPacks, picked, choose, disabled }) {
  return <div className="al-categories">
    {Object.entries(allPacks).map(([id, pack]) => <button key={id}
      className="al-pack" data-id={id} disabled={disabled}
      aria-pressed={id === picked} onClick={() => choose(id)}>
      <span className="al-cover-box"><Cover id={id} /></span>
      <span className="al-pack-info">
        <strong>{pack.title}</strong>
        <small className={pack.author ? 'al-author' : ''}>{pack.author ? 'От ' + pack.author : pack.description || 'Личный пак'}</small>
        <b>{countLabel(pack.words?.length ?? pack.size)}</b>
      </span>
      <span className="al-radio">{id === picked && <Check size={13} strokeWidth={4} />}</span>
    </button>)}
  </div>
}

function PackForm({ pack, save, cancel, saving }) {
  const [title, setTitle] = useState(pack?.title || '')
  const [raw, setRaw] = useState(pack?.words.join('\n') || '')
  const words = raw.split(/[,;\n]+/).map(x => x.trim().replace(/\s+/g, ' ')).filter(Boolean)
  const unique = new Set(words.map(w => w.toLowerCase().replaceAll('ё', 'е')))
  const warning = words.length !== unique.size ? 'Уберите повторяющиеся слова' :
    words.some(w => w.length > 60) ? 'На карточке помещается до 60 символов' :
    words.length > 500 ? 'В паке до 500 карточек' : ''
  return <form className="al-stack" onSubmit={e => { e.preventDefault(); save({ title, words }) }}>
    <input required placeholder="Название пака" aria-label="Название пака" maxLength={32}
      value={title} onChange={e => setTitle(e.target.value)} />
    <textarea rows={7} placeholder={'Слова и фразы через запятую или с новой строки'} aria-label="Карточки"
      value={raw} onChange={e => setRaw(e.target.value)} />
    <small>{warning || `Карточек — ${words.length} · от 5 до 500`}</small>
    <button className="al-main" disabled={saving || !title.trim() || !!warning || words.length < 5}>Сохранить пак</button>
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
      if (body.action === 'delete' && room?.local && room.pack === body.id) await act('pick', { id: 'warmup' })
      setEdit(null)
      toast.success(body.action === 'delete' ? 'Пак удалён' : 'Пак сохранён')
    }
    setSaving(false)
  }
  if (edit !== null) return <PackForm pack={packs.library[edit]} saving={saving} cancel={() => setEdit(null)}
    save={values => change({ ...values, action: 'save', id: edit || null })} />
  return <>
    <p>Паки сохраняются в вашем профиле. В лобби можно предложить один пак на игру.</p>
    {items.map(([id, p]) => <div key={id} className="al-panel">
      <div className="al-row">
        <strong>{p.title} · {p.words.length}</strong>
        <div className="al-row">
          <button disabled={saving} aria-label={'Изменить ' + p.title} onClick={() => setEdit(id)}><Pencil /></button>
          <button disabled={saving} aria-label={'Удалить ' + p.title} onClick={() => {
            if (window.confirm('Удалить пак «' + p.title + '»?')) change({ action: 'delete', id })
          }}><Trash2 /></button>
        </div>
      </div>
      {room?.phase === 'lobby' && <button className="al-alt" disabled={busy || saving}
        onClick={async () => {
          if (await act(room.local ? 'pick' : 'offer', { id })) close()
        }}>{host ? 'Выбрать для игры' : 'Предложить в лобби'}</button>}
    </div>)}
    {room?.offers?.['offer-' + room.me] && <button onClick={async () => {
      if (await act('withdraw')) close()
    }}>Отозвать предложение</button>}
    <button className="al-main" disabled={items.length >= 20 || saving} onClick={() => setEdit('')}><Plus />Создать пак</button>
  </>
}
