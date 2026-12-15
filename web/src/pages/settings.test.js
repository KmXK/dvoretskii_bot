import test from 'node:test'
import assert from 'node:assert/strict'
import { matchesFeature } from './settings.js'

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
