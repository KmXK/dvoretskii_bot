import test from 'node:test'
import assert from 'node:assert/strict'
import { matchesFeature, settingsTarget, guideLines, helpItems } from './settings.js'

const item = {
  title: 'Счётчик матов', key: 'curse', command: 'curse', aliases: ['badwords'],
  description: 'Наказания', active: true, options: { chart: { label: 'Ежедневный график' } },
}

test('поиск по названию, команде, алиасу и вложенным настройкам', () => {
  for (const q of ['счетчик', '/curse', 'BADWORDS', 'график', 'наказания']) {
    assert.ok(matchesFeature(item, q, 'all'))
  }
  assert.equal(matchesFeature(item, '/joke', 'all'), false)
})

test('фильтры учитывают состояние и наличие параметров', () => {
  assert.ok(matchesFeature(item, '', 'options'))
  assert.ok(matchesFeature(item, '', 'on'))
  assert.equal(matchesFeature(item, '', 'off'), false)
  assert.equal(matchesFeature({ ...item, options: {} }, '', 'options'), false)
})

test('ссылка открывает настройки группы или личного чата', () => {
  assert.equal(settingsTarget('settings_-100123456789'), '/settings/-100123456789')
  assert.equal(settingsTarget('settings_42'), '/settings/42')
  assert.equal(settingsTarget('preferences'), '/settings?personal=1')
  for (const bad of ['settings_', 'settings_0', 'settings_12/3', 'settings_999999999999999999', 'pets']) {
    assert.equal(settingsTarget(bad), null)
  }
})

test('справка учитывает доступ, примеры, основные команды и игры', () => {
  const guide = ['/curse · Счётчик\n\nПримеры\n/curse list', '/curse · Счётчик\n\n/curse chart']
  const entries = helpItems({
    features: [{ ...item, guide }, { key: 'hidden' }],
    help: { keys: ['curse'], commands: [{ key: 'help' }], games: { alias_game: 'Алиас' } },
  })
  assert.deepEqual(entries.map(i => i.key), ['help', 'curse', 'alias_game'])
  assert.equal(entries[2].path, '/alias')
  assert.ok(matchesFeature(entries[1], '/curse list', 'all', true))
  assert.deepEqual(guideLines(guide), ['Примеры', '/curse list', '/curse chart'])
})
