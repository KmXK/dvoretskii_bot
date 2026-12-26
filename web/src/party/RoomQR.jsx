import * as Dialog from '@radix-ui/react-dialog'
import { Drama, Fingerprint, MessagesSquare, QrCode, VenetianMask, X } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { titles } from './links'
import './roomQR.css'

const icons = { crocodile: Drama, spy: Fingerprint, mafia: VenetianMask, alias: MessagesSquare }

export default function RoomQR({ game, code, url }) {
  const Icon = icons[game] || QrCode
  return <Dialog.Root>
    <Dialog.Trigger className="party-qr-trigger" aria-label="Показать QR-код комнаты">
      <QrCode size={22} />
    </Dialog.Trigger>
    <Dialog.Portal>
      <Dialog.Overlay className="party-qr-shade" />
      <Dialog.Content className="party-qr" data-game={game}>
        <header>
          <Icon aria-hidden="true" size={27} />
          <Dialog.Title>{titles[game]}</Dialog.Title>
          <Dialog.Close aria-label="Закрыть"><X size={21} /></Dialog.Close>
        </header>
        <QRCodeSVG value={url} size={315} marginSize={4} level="M" fgColor="#10131b"
          title={'Войти в комнату ' + code} className="party-qr-image" />
        <Dialog.Description>{code}</Dialog.Description>
      </Dialog.Content>
    </Dialog.Portal>
  </Dialog.Root>
}
