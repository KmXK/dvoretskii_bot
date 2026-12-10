import assert from 'node:assert/strict'
import test from 'node:test'
import { prepareEvents, visibleEvents } from './events.js'

function row(id, container, message) {
  return { id: String(id), container, message, timestamp: `2026-12-10T12:00:00.00${id}Z` }
}

test('recognizes explicit severity and attaches a traceback to its container', () => {
  const events = prepareEvents([
    row(1, 'bot', '2026-12-10 12:00:00.001 - [bot.py:532] - ERROR - Handler failed'),
    row(2, 'caddy', '{"level":"info","logger":"server","msg":"server running"}'),
    row(3, 'bot', 'Traceback (most recent call last):'),
    row(4, 'bot', '  File "main.py", line 2, in run'),
    row(5, 'bot', 'RuntimeError: example'),
  ])
  assert.equal(events.length, 2)
  assert.equal(events[0].level, 'error')
  assert.equal(events[0].source, 'bot.py:532')
  assert.equal(events[0].summary, 'Handler failed')
  assert.match(events[0].detail, /RuntimeError: example/)
  assert.equal(events[1].level, 'info')
  assert.equal(visibleEvents(events, { level: 'error', query: 'example', hideNoise: true }).length, 1)
})

test('filters routine successes while retaining service errors and useful summaries', () => {
  const events = prepareEvents([
    row(1, 'bot', '2026-12-10 12:00:00,001 [aiohttp.access] INFO 127.0.0.1 "GET /api/admin/logs?container=bot HTTP/1.1" 200 500 "-" "Mozilla"'),
    row(2, 'bot', '2026-12-10 12:00:00,002 [httpx] INFO HTTP Request: POST http://telegram-api/bot/getUpdates "HTTP/1.1 200 OK"'),
    row(3, 'caddy', '{"level":"info","msg":"handled request","status":503,"request":{"method":"GET","uri":"/api/admin/logs"}}'),
  ])
  assert.equal(events[0].summary, 'GET /api/admin/logs?container=bot · 200')
  assert.doesNotMatch(events[0].summary, /Mozilla/)
  assert.equal(visibleEvents(events, { level: 'all', query: '', hideNoise: true }).length, 1)
  assert.equal(events[2].level, 'error')
  assert.equal(events[2].summary, 'GET /api/admin/logs · 503')
})
