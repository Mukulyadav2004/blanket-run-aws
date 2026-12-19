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
