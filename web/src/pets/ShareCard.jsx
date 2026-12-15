import { useState } from 'react'
import { Copy, Download, Send, Share2, X } from 'lucide-react'

export default function ShareCard({ card, close, telegram, showTip }) {
  const [busy, setBusy] = useState(false)
  const [manual, setManual] = useState(false)
  const { image, url, code, title } = card
  const canSend = telegram || navigator.share
  async function copy() {
    try {
      await navigator.clipboard.writeText(url)
      showTip('Ссылка скопирована')
    } catch {
      // Clipboard API is unavailable over plain HTTP, including a private preview.
      const input = document.createElement('input')
      input.value = url
      document.body.append(input)
      input.select()
      try {
        if (!document.execCommand('copy')) throw Error()
        showTip('Ссылка скопирована')
      } catch {
        setManual(true)
      } finally {
        input.remove()
      }
    }
  }
  async function share() {
    setBusy(true)
    try {
      const blob = await (await fetch(image)).blob()
      if (telegram) await telegram(blob, code)
      else {
        const data = { title: 'Чистые лапки', text: title }
        if (url) data.url = url
        const files = [new File([blob], 'paws.jpg', { type: blob.type })]
        if (navigator.canShare?.({ ...data, files })) data.files = files
        else if (!url) {
          showTip('Сохрани фото и отправь его в чат')
          return
        }
        await navigator.share(data)
      }
    } catch (e) {
      if (e.name !== 'AbortError') showTip(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="paw-modal paw-photo" onClick={close}>
      <div role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
        <button className="paw-round" aria-label="Закрыть" onClick={close}>
          <X />
        </button>
        <img src={image} alt={title} />
        {url && <p>{title}</p>}
        <div className="paw-row">
          {url && (
            <button onClick={copy}>
              <Copy size={18} />
              Копировать ссылку
            </button>
          )}
          <a href={image} download="paws.jpg">
            <Download size={18} />
            Сохранить
          </a>
          {!canSend && url?.startsWith('https://t.me/') && (
            <a
              className="paw-cta"
              target="_blank"
              rel="noopener noreferrer"
              href={'https://t.me/share/url?' + new URLSearchParams({ url, text: title })}
            >
              <Send size={18} />В Telegram
            </a>
          )}
          {canSend && (
            <button className="paw-cta" disabled={busy} onClick={share}>
              {telegram ? <Send size={18} /> : <Share2 size={18} />}
              {busy ? 'Готовим…' : telegram ? 'В Telegram' : 'Поделиться'}
            </button>
          )}
        </div>
        {manual && (
          <input aria-label="Ссылка на игру" readOnly value={url} onFocus={(e) => e.target.select()} />
        )}
      </div>
    </div>
  )
}
