import test from 'node:test'
import assert from 'node:assert/strict'
import { normalizeCode, roomTarget } from './links.js'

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
