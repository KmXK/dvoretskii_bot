import { test } from 'node:test'
import assert from 'node:assert/strict'
import { openShareDialog } from '../src/pets/share.js'

function telegramView() {
  const events = new Map()
  const opened = []
  return {
    events,
    opened,
    onEvent(name, fn) {
      assert.ok(!events.has(name))
      events.set(name, fn)
    },
    offEvent(name, fn) {
      assert.equal(events.get(name), fn)
      events.delete(name)
    },
    postEvent(name, callback, { id }) {
      assert.equal(name, 'web_app_send_prepared_message')
      opened.push(id)
      callback()
    },
  }
}

test('sharing again opens only the new card even if Telegram never reported closing the first', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const view = telegramView()
  const first = openShareDialog('photo', view)
  t.mock.timers.tick(5000)
  await first
  assert.equal(view.events.size, 0)
  assert.deepEqual(view.opened, ['photo'])

  const second = openShareDialog('invite', view)
  view.events.get('prepared_message_sent')()
  await second
  assert.equal(view.events.size, 0)
  assert.deepEqual(view.opened, ['photo', 'invite'])
})

test('sending and cancelling both release the button immediately, including for the same card', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const view = telegramView()
  for (const event of ['prepared_message_sent', 'prepared_message_failed', 'prepared_message_sent']) {
    const pending = openShareDialog('result', view)
    view.events.get(event)()
    await pending
    assert.equal(view.events.size, 0)
  }
  assert.deepEqual(view.opened, ['result', 'result', 'result'])
})

test('an unavailable native picker releases its listeners and reports an error', async () => {
  const view = telegramView()
  view.postEvent = (_, callback) => callback({ notAvailable: true })
  await assert.rejects(openShareDialog('photo', view), /Не удалось открыть Telegram/)
  assert.equal(view.events.size, 0)
})

test('a client without the WebView bridge can still use the SDK picker', async () => {
  const webApp = {
    shareMessage(id, done) {
      assert.equal(id, 'invite')
      done(false)
    },
  }
  await openShareDialog('invite', undefined, webApp)
})
