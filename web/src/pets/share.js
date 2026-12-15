// The bundled SDK keeps a global shareMessage lock until Telegram reports
// success or cancellation. If that event is lost, even the next card is blocked.
// Use the same native picker with a bounded double-tap guard local to this card.
export async function openShareDialog(id, webView, webApp) {
  let timer, done
  try {
    await new Promise((resolve, reject) => {
      done = resolve
      timer = setTimeout(resolve, 1000)
      if (!webView?.postEvent) {
        webApp.shareMessage(id, done)
        return
      }
      webView.onEvent('prepared_message_sent', done)
      webView.onEvent('prepared_message_failed', done)
      webView.postEvent(
        'web_app_send_prepared_message',
        (error) => {
          if (error) reject(Error('Не удалось открыть Telegram'))
        },
        { id },
      )
    })
  } finally {
    clearTimeout(timer)
    webView?.offEvent?.('prepared_message_sent', done)
    webView?.offEvent?.('prepared_message_failed', done)
  }
}
