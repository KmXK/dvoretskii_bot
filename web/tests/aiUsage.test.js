import test from 'node:test'
import assert from 'node:assert/strict'
import { timeline, money, percent } from '../src/pages/aiUsage.js'

test('Minsk hourly buckets retain gaps and unknown prices', () => {
  const start = Date.parse('2026-12-29T21:00:00Z') / 1000
  const rows = timeline({ start, step: 3600, end: start + 7201, series: [
    { name: 0, calls: 1, cost: null }, { name: 2, calls: 2, cost: 0.1 },
  ] })
  assert.deepEqual(rows.map(row => row.cost), [null, 0, .1])
  assert.equal(rows[0].label, '00:00')
  assert.equal(money(null), '—')
  assert.notEqual(money(0), money(null))
  assert.equal(percent(0, 0), '—')
  assert.equal(percent(15, 30), '50%')
})
