import { expect, test, vi } from 'vitest'
import { ApiError, type NeedEdit, type Once } from './api'
import { playStory, type Caption } from './story'
import type { Board } from './types'

const at = (seconds: number) => new Date(Date.UTC(2026, 11, 18, 12, 0, seconds)).toISOString()

/** A small stand-in for the backend: the claim expires, and the van leads to a proposal. */
function theatre({ used = false, expires = true, viewerAnswers = '' } = {}) {
  const board = {
    round_id: 'r1',
    storm: used ? {} : null,
    reroutes: [],
    claims: [
      { claim_id: 'seed-maya', volunteer_id: 'vol:maya', shelter_id: 'a', sku: 'BLANKET_WOOL', qty: 15, status: 'PICKED_UP' },
    ],
    hubs: [{ hub_id: 'alpha', name: 'Hub Alpha' }],
    stock: [{ hub_id: 'alpha', sku: 'BLANKET_WOOL', available_qty: 25 }],
    volunteers: [{ id: 'vol:maya', name: 'Maya' }],
    shelters: [
      { shelter_id: 'a', name: 'Shelter A', severity: 'NORMAL' },
      { shelter_id: 'b', name: 'Shelter B', severity: 'CRITICAL' },
    ],
    needs: [
      { shelter_id: 'a', sku: 'BLANKET_WOOL', open_qty: 5, requested_qty: 20, delivered_qty: 0, version: 1 },
      { shelter_id: 'b', sku: 'BLANKET_WOOL', open_qty: 25, requested_qty: 25, delivered_qty: 0, version: 1 },
    ],
  } as unknown as Board
  const log: string[] = []
  const said: Caption[] = []
  let looks = 0
  /** Like the server: the first request with a key does the work, and a repeated one gets its result. */
  const results = new Map<string, unknown>()
  function first<T>(once: Once | undefined, work: () => T): T {
    const key = once?.idempotencyKey
    if (!key) return work()
    if (!results.has(key)) results.set(key, work())
    return results.get(key) as T
  }
  const api = {
    reset: vi.fn(async (_sid: string, once?: Once) => first(once, () => {
      log.push('reset')
      board.storm = null
      board.round_id = 'r2'
      return { sid: 's' }
    })),
    storm: vi.fn(async (_sid: string, once?: Once) => first(once, () => {
      log.push('storm')
      return { committed: 10, out_of_stock: 35, passed: true }
    })),
    claim: vi.fn(async (_sid: string, actor: string, plan: object, once?: Once) => first(once, () => {
      log.push('claim')
      const claim = { ...plan, claim_id: 'c', volunteer_id: actor, status: 'CLAIMED', simulated: true, created_at: at(0), lease_expires_at: at(60) }
      board.claims.push(claim as never)
      return { claim }
    })),
    setNeed: vi.fn(async (_sid: string, _actor: string, _shelter: string, _sku: string, edit: NeedEdit) => {
      const need = board.needs[0]!
      if (edit.expected_version !== need.version) throw new ApiError('STALE_VERSION', 'Someone else changed this.')
      Object.assign(need, { requested_qty: edit.requested_qty, version: need.version + 1 })
      log.push('van')
      const status = viewerAnswers || 'PROPOSED'
      board.reroutes.push({
        reroute_id: 'r', claim_id: 'seed-maya', volunteer_id: 'vol:maya', from_shelter: 'a', to_shelter: 'b', sku: 'BLANKET_WOOL', qty: 15, status,
      } as never)
      return {}
    }),
    accept: vi.fn(async () => {
      if (board.reroutes[0]!.status !== 'PROPOSED') throw new ApiError('PROPOSAL_CLOSED', 'Already answered.')
      log.push('accept')
      board.reroutes[0]!.status = 'ACCEPTED'
      board.claims[0]!.shelter_id = 'b'
      return {}
    }),
    deliver: vi.fn(async () => {
      if (board.claims[0]!.status === 'DELIVERED') throw new ApiError('WRONG_STATUS', 'Already delivered.')
      log.push('deliver')
      board.claims[0]!.status = 'DELIVERED'
      return {}
    }),
  }
  const play = () =>
    playStory({
      sid: 's',
      look: async () => {
        const made = board.claims.find((c) => c.claim_id === 'c')
        if (made && expires && ++looks > 3) made.status = 'EXPIRED'
        return board
      },
      show: (actor) => log.push(`show ${actor}`),
      say: (caption) => said.push(caption),
      sleep: async () => undefined,
      api: api as never,
    })
  return { play, log, said, api, board }
}

test('a fresh board plays storm, abandoned pickup, van, accept and delivery, each on the right screen', async () => {
  const { play, log, said, api } = theatre()
  await play()
  expect(log).toEqual([
    'show judge', 'storm', 'show vol:rohit', 'claim', 'show desk:a', 'van', 'show vol:maya', 'accept', 'deliver',
    'show judge',
  ])
  expect([...new Set(said.map((c) => c.step))]).toEqual([1, 2, 3, 4, 5])
  expect(said.at(-1)!.text).toContain('15 blankets delivered to Shelter B')
  expect(said.find((c) => c.step === 2)!.text).toContain('This is a real AWS Step Functions timer, not an animation.')
  expect(api.claim.mock.calls[0]![2]).toMatchObject({ simulated: true, story: true })
})

test('the last words wait until no pickup timer is running', async () => {
  const { play, said, board } = theatre()
  const storm = { claim_id: 'storm', volunteer_id: 'vol:sim-01', status: 'CLAIMED', qty: 1, lease_expires_at: at(75) }
  board.claims.push(storm as never)
  let looks = 0
  const statusAtTheEnd: string[] = []
  const claims = board.claims
  Object.defineProperty(board, 'claims', {
    get: () => {
      if (said.at(-1)?.text.startsWith('The last pickup timers') && ++looks > 3) storm.status = 'EXPIRED'
      return claims
    },
  })
  said.push = (caption) => {
    if (caption.text.includes('accounted for')) statusAtTheEnd.push(storm.status)
    return Array.prototype.push.call(said, caption)
  }
  await play()
  expect(said.some((c) => c.until === Date.parse(at(75)))).toBe(true)
  expect(statusAtTheEnd).toEqual(['EXPIRED'])
})

test('a board that was used before is reset first', async () => {
  const { play, log } = theatre({ used: true })
  await play()
  expect(log.slice(0, 3)).toEqual(['show judge', 'reset', 'storm'])
})

test('two pages that play on the same board do every step once between them', async () => {
  for (const used of [false, true]) {
    const { play, log } = theatre({ used })
    await Promise.all([play(), play()])
    const steps = log.filter((entry) => !entry.startsWith('show'))
    expect(steps).toEqual([...(used ? ['reset'] : []), 'storm', 'claim', 'van', 'accept', 'deliver'])
  }
})

test('a story played again after a stop joins the storm that is still running', async () => {
  const { play, api } = theatre()
  await play()
  const [first] = api.storm.mock.calls
  const again = theatre()
  await again.play()
  // The key depends on the round only, so the server sees the same request.
  expect(again.api.storm.mock.calls[0]![1]!.idempotencyKey).toBe(first![1]!.idempotencyKey)
})

test('it stops when another page starts the board over', async () => {
  const { play, api, board, log } = theatre()
  api.claim.mockImplementationOnce(async () => {
    board.round_id = 'other'
    return { claim: { qty: 5, sku: 'BLANKET_WOOL', created_at: at(0), lease_expires_at: at(60) } } as never
  })
  await expect(play()).rejects.toThrow('started this board over')
  expect(log).not.toContain('van')
})

test('it says so when the blankets do not come back', async () => {
  await expect(theatre({ expires: false }).play()).rejects.toThrow('longer than they should')
})

test('a viewer who answers the card first is not overruled', async () => {
  const { play, said, api } = theatre({ viewerAnswers: 'DECLINED' })
  await play()
  expect(api.accept).not.toHaveBeenCalled()
  expect(said.some((c) => c.text.includes('said no'))).toBe(true)
  expect(said.at(-1)!.text).toContain('delivered to Shelter A')
})
