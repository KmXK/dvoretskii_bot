const LEVELS = {
  TRACE: 'debug', DEBUG: 'debug', INFO: 'info', NOTICE: 'info',
  WARN: 'warn', WARNING: 'warn', ERROR: 'error', CRITICAL: 'error',
  FATAL: 'error', PANIC: 'error',
}

const STAMP = /^\d{4}-\d{2}-\d{2}[T ]\d\d:\d\d:\d\d(?:[.,]\d+)?(?:Z|[+-]\d\d:\d\d)?\s+/
const PYTHON = /^(?:-\s+)?\[([^\]]+)\]\s+(?:-\s+)?([a-z]+)\s+(?:-\s+)?(.*)$/is
const PREFIX = /^\[?([a-z]+)\]?(?:\s*[:-]\s*|\s+)(.*)$/is
const ACCESS = /"(GET|POST|PUT|PATCH|DELETE|HEAD|OPTIONS) (\S+) HTTP\/[^"]+"\s+(\d{3})\b/
const CONTINUATION = /^(?:\s|Traceback \(most recent call last\):|(?:[\w.]+(?:Error|Exception)|Exception):|During handling of the above exception|The above exception was)/

function jsonMessage(raw) {
  if (!raw.startsWith('{')) return null
  try {
    const data = JSON.parse(raw)
    return data && typeof data.msg === 'string' ? data : null
  } catch {
    return null
  }
}

function accessMessage(raw, json) {
  if (typeof json?.request?.method === 'string' && typeof json.request.uri === 'string'
      && Number.isInteger(json.status)) {
    return [json.request.method, json.request.uri, json.status]
  }
  const access = ACCESS.exec(raw)
  if (access) return [access[1], access[2], Number(access[3])]
  return null
}

function routine(message, level, access) {
  if (level === 'error' || level === 'warn') return false
  if (access) {
    const path = access[1].split('?')[0]
    return access[2] < 400 && (
      path === '/api/admin/logs' ||
      path === '/health' || path === '/healthz' || path === '/metrics'
    )
  }
  return /\/getUpdates\b.*HTTP\/[\d.]+ 200\b/.test(message) ||
    /^(?:Got update|Update Call)$/.test(message)
}

function parseEvent(record) {
  const raw = record.message
  const body = raw.replace(STAMP, '')
  const structured = jsonMessage(body)
  const python = PYTHON.exec(body)
  const prefix = PREFIX.exec(body)
  const level = LEVELS[String(structured?.level || python?.[2] || prefix?.[1]).toUpperCase()]
  const source = typeof structured?.logger === 'string' ? structured.logger : (python && level ? python[1] : '')
  const message = structured?.msg || (level ? python?.[3] ?? prefix?.[2] : null) || body
  const access = accessMessage(message, structured)
  const severity = access && access[2] >= 400 ? (access[2] >= 500 ? 'error' : 'warn') : level || 'other'
  return {
    ...record,
    level: severity,
    source,
    summary: access ? `${access[0]} ${access[1]} · ${access[2]}` : message.split('\n')[0],
    detail: structured ? JSON.stringify(structured, null, 2) : raw,
    noise: routine(message, severity, access),
  }
}

export function prepareEvents(records) {
  const events = []
  const last = new Map()
  for (const record of records) {
    const event = parseEvent(record)
    const previous = last.get(event.container)
    const delay = previous ? Date.parse(event.timestamp) - Date.parse(previous.timestamp) : Infinity
    if (event.level === 'other' && delay >= 0 && delay < 1500 && CONTINUATION.test(record.message)
        && previous.detail.length < 32768) {
      previous.detail += '\n' + event.detail
      previous.noise = false
      continue
    }
    events.push(event)
    last.set(event.container, event)
  }
  return events
}

export function visibleEvents(events, { level, query, hideNoise }) {
  const match = query.trim().toLowerCase()
  return events.filter(event => (level === 'all' || event.level === level)
    && (!hideNoise || !event.noise)
    && (!match || [event.summary, event.detail, event.container, event.source, event.level]
      .some(value => value.toLowerCase().includes(match))))
}
