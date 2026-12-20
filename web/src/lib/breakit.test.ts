import { expect, test } from 'vitest'
import type { Reply } from './api'
import { answerForAnother, claimTooMany, sendTwice, type Bench } from './breakit'
import type { Board } from './types'

/** A small stand-in for the server, which can be told to misbehave. */
function server({ sloppy = false } = {}) {
  let free = 25
  const board = () =>
    ({
      stock: [{ hub_id: 'storm-1', sku: 'BLANKET_WOOL', available_qty: 0 }, { hub_id: 'alpha', sku: 'BLANKET_WOOL', available_qty: free }],
      hubs: [{ hub_id: 'alpha', name: 'Hub Alpha — Deccan' }],
      shelters: [{ shelter_id: 'b', name: 'Swargate', severity: 'CRITICAL' }],
      needs: [{ shelter_id: 'storm-1', sku: 'BLANKET_WOOL', open_qty: 90 }, { shelter_id: 'b', sku: 'BLANKET_WOOL', open_qty: 25 }],
      volunteers: [{ id: 'vol:maya', name: 'Maya' }, { id: 'vol:arjun', name: 'Arjun' }, { id: 'vol:kabir', name: 'Kabir' }],
      claims: [{ claim_id: 'seed-maya', shelter_id: 'b' }],
      reroutes: [{ reroute_id: 'r', claim_id: 'seed-maya', volunteer_id: 'vol:maya', status: 'ACCEPTED', created_at: '' }],
    }) as unknown as Board
  const sent: { path: string; actor: string; body: unknown; key?: string }[] = []
  const results = new Map<string, unknown>()
  const ask: Bench['ask'] = async (_method, path, { actor, body, idempotencyKey: key }) => {
    sent.push({ path, actor, body, key })
    const answer = (status: number, body: unknown, replayed = false): Reply => ({ status, body, replayed })
    if (path.endsWith('/accept')) {
      return actor === 'vol:maya' || sloppy ? answer(200, {}) : answer(403, { code: 'NOT_YOUR_CLAIM' })
    }
    const { qty } = body as { qty: number }
    if (results.has(key!) && !sloppy) {
      const { claim } = results.get(key!) as { claim: object }
      return answer(201, { claim: Object.fromEntries(Object.entries(claim).reverse()) }, true) // as the real one does
    }
    if (qty > free) {
      if (sloppy) free -= 1
      return answer(409, { code: 'OUT_OF_STOCK', live: { available_qty: free } })
    }
    free -= qty
    results.set(key!, { claim: { claim_id: `c${sent.length}`, qty, status: 'CLAIMED' } })
    return answer(201, results.get(key!))
  }
  return { sent, bench: { sid: 's', look: async () => board(), ask } }
}

test('999 blankets: a real request, its real answer, and the stock before and after', async () => {
  const { sent, bench } = server()
  const trial = await claimTooMany(bench)
  expect(sent).toMatchObject([{ path: '/sessions/s/claims', body: { hub_id: 'alpha', shelter_id: 'b', qty: 999, simulated: true } }])
  expect(trial.held).toBe(true)
  expect(trial.verdict).toBe('Refused. Hub Alpha had 25 blankets free before, and has 25 now.')
  expect(trial.calls[0]!.reply).toMatchObject({ status: 409, body: { code: 'OUT_OF_STOCK' } })
})

test('another volunteer answers: 403, and the trip stays as it was', async () => {
  const { sent, bench } = server()
  const trial = await answerForAnother(bench)
  expect(sent).toMatchObject([{ path: '/sessions/s/reroutes/r/accept', actor: 'vol:arjun' }])
  expect(trial).toMatchObject({ held: true, calls: [{ reply: { status: 403, body: { code: 'NOT_YOUR_CLAIM' } } }] })
})

test('the same claim twice: one key, one answer, one blanket', async () => {
  const { sent, bench } = server()
  const trial = await sendTwice(bench)
  expect(sent).toHaveLength(2)
  expect(sent[0]).toEqual(sent[1])
  expect(trial.held).toBe(true)
  expect(trial.verdict).toContain('25 before, 24 after the first, 24 after the second')
  expect(trial.calls.map((call) => call.reply.replayed)).toEqual([false, true])
})

test('a server that gives in is reported as broken', async () => {
  for (const attempt of [claimTooMany, answerForAnother, sendTwice]) {
    expect((await attempt(server({ sloppy: true }).bench)).held).toBe(false)
  }
})
