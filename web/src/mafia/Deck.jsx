import { useState } from 'react'
import * as Dialog from '@radix-ui/react-dialog'
import { Check, Images, ImagePlus, Trash2, X } from 'lucide-react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'
import { Portrait } from './Cards'

async function crop(file) {
  const img = new Image()
  img.src = URL.createObjectURL(file)
  try {
    await img.decode()
    const canvas = document.createElement('canvas')
    canvas.width = 480
    canvas.height = 720
    const ratio = Math.max(480 / img.naturalWidth, 720 / img.naturalHeight)
    const w = img.naturalWidth * ratio
    const h = img.naturalHeight * ratio
    canvas.getContext('2d').drawImage(img, (480 - w) / 2, (720 - h) / 2, w, h)
    return canvas.toDataURL('image/jpeg', 0.9).split(',')[1]
  } finally {
    URL.revokeObjectURL(img.src)
  }
}

export function Upload({ label, onUpload, onReading, disabled }) {
  const toast = useToast()
  const [reading, setReading] = useState(false)
  async function pick(e) {
    const file = e.target.files[0]
    e.target.value = ''
    if (!file) return
    onReading?.(true)
    setReading(true)
    try {
      await onUpload(await crop(file))
    } catch {
      toast.error('Не удалось загрузить фото. Выберите другое изображение.')
    } finally {
      onReading?.(false)
      setReading(false)
    }
  }
  return (
    <label className="mf-btn cursor-pointer focus-within:ring-2">
      <ImagePlus size={16} />{reading ? 'Обработка…' : label}
      <input className="sr-only" type="file" accept="image/*" disabled={disabled || reading} onChange={pick} />
    </label>
  )
}

export default function Deck({ rules, room, act, busy }) {
  const [open, setOpen] = useState(false)
  const [profile, setImages] = useState(null)
  const images = room?.local ? room.images : profile
  const [saving, setSaving] = useState(false)
  const toast = useToast()
  const cards = rules.classic.cards
  const names = new Set([...(room?.roles || cards.map(c => c.name)), ...Object.keys(images || {})])
  async function load(show) {
    setOpen(show)
    if (!show || room?.local) return
    setImages(null)
    try {
      setImages(await api.get('/api/mafia/deck'))
    } catch {
      toast.error('Не удалось открыть колоду')
      setOpen(false)
    }
  }
  async function save(name, image) {
    if (room?.local) {
      const updated = { ...room.images }
      if (image) updated[name] = 'data:image/jpeg;base64,' + image
      else delete updated[name]
      act('images', { images: updated })
      return
    }
    setSaving(true)
    try {
      setImages(await api.post('/api/mafia/deck', { name, image }))
    } catch (e) {
      toast.error(e.status ? e.message : 'Не удалось сохранить портрет')
    } finally {
      setSaving(false)
    }
  }
  async function importProfile() {
    setSaving(true)
    try {
      const photos = await api.get('/api/mafia/deck')
      if (!Object.keys(photos).length) toast.info('В профиле нет портретов')
      else act('images', { images: { ...photos, ...room.images } })
    } catch {
      toast.error('Для загрузки из профиля нужна сеть')
    } finally {
      setSaving(false)
    }
  }
  async function share(action) {
    if (await act(action)) {
      toast.success(action === 'offer' ? 'Колода доступна ведущему' : 'Колода отозвана')
      setOpen(false)
    }
  }
  return (
    <Dialog.Root open={open} onOpenChange={load}>
      <Dialog.Trigger className="mf-line mf-gold text-sm font-bold">{room?.offered ? <Check aria-label="Колода предложена" /> : <Images />}Моя колода</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/75 backdrop-blur-md" />
        <Dialog.Content className="mafia mf-dialog mf-library">
          <Dialog.Close className="mf-icon absolute top-3 right-3" aria-label="Закрыть"><X size={20} /></Dialog.Close>
          <Dialog.Title className="text-xl font-bold mb-2">Моя колода</Dialog.Title>
          <Dialog.Description className="sr-only">Портреты ролей</Dialog.Description>
          {room?.local && <button className="mf-btn w-full mb-3" disabled={saving} onClick={importProfile}>
            Добавить фото из профиля
          </button>}
          {room && !room.local && <div className="mb-4 space-y-2">
            <button disabled={busy || saving || !Object.keys(images || {}).length}
              className="mf-btn mf-primary w-full" onClick={() => share('offer')}>
              {room.offered ? 'Обновить предложение' : 'Предложить колоду'}
            </button>
            {room.offered && <button className="mf-btn w-full" disabled={busy} onClick={() => share('withdraw')}>Отозвать колоду</button>}
          </div>}
          {images ? [...names].map(name => (
            <div className="mf-row" key={name}>
              <Portrait art={cards.find(c => c.name === name)?.art} image={images[name]} />
              <b className="flex-1">{name}</b>
              <Upload onReading={setSaving} label={images[name] ? 'Заменить' : 'Фото'} disabled={saving} onUpload={value => save(name, value)} />
              {images[name] && <button className="mf-icon" aria-label={'Удалить фото ' + name} disabled={saving}
                onClick={() => save(name, null)}><Trash2 size={16} /></button>}
            </div>
          )) : <p>Загрузка…</p>}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
