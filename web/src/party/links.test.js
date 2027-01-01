import test from 'node:test'
import assert from 'node:assert/strict'
import { normalizeCode, roomTarget, shareInvitation } from './links.js'

test('Telegram invites keep the game and prefill the code', () => {
  for (const game of ['spy', 'alias', 'mafia', 'crocodile']) {
    assert.equal(roomTarget(game + '_TJ5GD4'), '/' + game + '?code=TJ5GD4')
  }
  for (const token of ['spy_', 'spy_ABCDEF?', 'other_ABCDEF', 'spy_123456', 'bill_123', 'mafia_ABCDEFG']) {
    assert.equal(roomTarget(token), undefined)
  }
})

test('pasted room codes accept spaces and lowercase', () => {
  assert.equal(normalizeCode(' tj5 gd4  '), 'TJ5GD4')
  assert.equal(normalizeCode(null), '')
})

test('open the link picker once if the card is unavailable or fails, never after cancellation', async () => {
  let opened = 0
  const picker = () => opened++
  await shareInvitation(() => true, picker)
  await shareInvitation(() => { throw new DOMException('cancelled', 'AbortError') }, picker)
  assert.equal(opened, 0)
  await shareInvitation(() => false, picker)
  assert.equal(opened, 1)
  await shareInvitation(async () => { throw Error('Telegram unavailable') }, picker)
  assert.equal(opened, 2)
})
