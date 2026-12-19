import { afterEach, expect, test, vi } from 'vitest'
import { ApiError, api, plainMessage, runsOnAws } from './api'

const claim = { hub_id: 'alpha', shelter_id: 'b', sku: 'BLANKET_WOOL', qty: 5 }

function answer(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status })
}

function serve(...answers: (Response | Error)[]) {
  const calls = vi.fn(async (_url: string, _init: RequestInit) => {
    const next = answers.shift()
    if (next instanceof Error) throw next
    return next!
  })
  vi.stubGlobal('fetch', calls)
  return calls
}

afterEach(() => vi.unstubAllGlobals())

test('a claim that meets contention or a lost connection is retried with the same key', async () => {
  const calls = serve(
    answer(503, { code: 'CONTENTION', message: 'Busy', retry_after_ms: 1 }),
    new TypeError('Failed to fetch'),
    answer(201, { claim: { claim_id: 'c1' } }),
  )
  expect((await api.claim('s', 'vol:maya', claim)).claim.claim_id).toBe('c1')
  const headers = calls.mock.calls.map(([, init]) => init.headers as Record<string, string>)
  expect(new Set(headers.map((h) => h['Idempotency-Key'])).size).toBe(1)
  expect(headers[0]!['X-Actor']).toBe('vol:maya')
})

test('a refusal is not retried, and carries the live numbers', async () => {
  const calls = serve(answer(409, { code: 'OUT_OF_STOCK', message: 'Not enough left.', live: { available_qty: 3 } }))
  const error = await api.claim('s', 'vol:maya', claim).catch((e) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect([error.code, error.live.available_qty]).toEqual(['OUT_OF_STOCK', 3])
  expect(calls).toHaveBeenCalledTimes(1)
})

test.each([
  ['an HTML error page', new Response('<html>Traceback (most recent call last)</html>', { status: 502 })],
  ['an internal error', answer(500, { code: 'INTERNAL', message: 'KeyError: PK' })],
  ['a dead connection', new TypeError('Failed to fetch')],
])('%s becomes a plain sentence', async (_, reply) => {
  serve(reply)
  const message = plainMessage(await api.board('s', 'judge').catch((e) => e))
  expect(message).toMatch(/try again/)
  expect(message).not.toMatch(/Traceback|KeyError|fetch/)
})

test('only an API on AWS counts as running on AWS', () => {
  expect(runsOnAws('https://abc123.execute-api.ap-southeast-2.amazonaws.com')).toBe(true)
  expect(runsOnAws('http://localhost:8787')).toBe(false)
  expect(runsOnAws('https://amazonaws.com.example.org')).toBe(false)
})

const keysOf = (calls: ReturnType<typeof serve>) =>
  calls.mock.calls.map(([, init]) => (init.headers as Record<string, string>)['Idempotency-Key'])

test('without a key, nothing is sent twice', async () => {
  const unprotected = {
    createSession: () => api.createSession(),
    setAi: () => api.setAi('s', true),
    setColdWave: () => api.setColdWave('s', true),
  }
  for (const [name, send] of Object.entries(unprotected)) {
    for (const failure of [answer(429, {}), answer(503, {}), answer(409, { code: 'IN_PROGRESS', message: '' }), new TypeError('lost')]) {
      const calls = serve(failure)
      await expect(send(), name).rejects.toBeInstanceOf(ApiError)
      expect(calls, name).toHaveBeenCalledTimes(1)
      expect(keysOf(calls)).toEqual([undefined])
    }
  }
})

test.each(['storm', 'reset'] as const)('a %s that is already running is waited for with the same key', async (name) => {
  vi.useFakeTimers()
  try {
    const calls = serve(answer(409, { code: 'IN_PROGRESS', message: '' }), answer(429, {}), answer(200, { done: true }))
    const result = api[name]('s', { idempotencyKey: 'story-1' })
    await vi.runAllTimersAsync()
    expect(await result).toEqual({ done: true })
    expect(keysOf(calls)).toEqual(['story-1', 'story-1', 'story-1'])
  } finally {
    vi.useRealTimers()
  }
})

test('every tap on the storm has a key of its own', async () => {
  const calls = serve(answer(200, {}), answer(200, {}))
  await api.storm('s')
  await api.storm('s')
  const [first, second] = keysOf(calls)
  expect(first).toBeTruthy()
  expect(second).not.toBe(first)
})

test('a stopped request is not tried again', async () => {
  const stop = new AbortController()
  const calls = serve(answer(429, {}))
  const result = api.storm('s', { signal: stop.signal })
  setTimeout(() => stop.abort(), 10)
  await expect(result).rejects.not.toBeInstanceOf(ApiError)
  expect(calls).toHaveBeenCalledTimes(1)
})
