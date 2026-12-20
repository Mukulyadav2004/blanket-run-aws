import { expect, test, vi } from 'vitest'
import { ApiError, type NeedEdit, type Once } from './api'
import { stormKey } from './board'
import { playStory, type Caption } from './story'
import type { Board } from './types'

const at = (seconds: number) => new Date(Date.UTC(2026, 11, 18, 12, 0, seconds)).toISOString()

/** A small stand-in for the backend: the claim expires, and the van leads to a proposal. */
function theatre({ used = false, expires = true, viewerAnswers = '' } = {}) {
  const board = {
    round_id: 'r1',
    server_time: at(0),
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
      { shelter_id: 'c', name: 'Shelter C', severity: 'NORMAL' },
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
        reroute_id: 'r', claim_id: 'seed-maya', volunteer_id: 'vol:maya', from_shelter: 'a', to_shelter: 'b', sku: 'BLANKET_WOOL', qty: 15, status, expires_at: at(300),
      } as never)
      return {}
    }),
    accept: vi.fn(async (_sid: string, _actor: string, id: string) => {
      const proposal = board.reroutes.find((r) => r.reroute_id === id)!
      if (proposal.status !== 'PROPOSED') throw new ApiError('PROPOSAL_CLOSED', 'Already answered.')
      log.push('accept')
      proposal.status = 'ACCEPTED'
      board.claims[0]!.shelter_id = proposal.to_shelter
      return {}
    }),
    deliver: vi.fn(async () => {
      if (board.claims[0]!.status === 'DELIVERED') throw new ApiError('WRONG_STATUS', 'Already delivered.')
      log.push('deliver')
      board.claims[0]!.status = 'DELIVERED'
      return { claim: { ...board.claims[0]! } }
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

test('a whole story runs one storm, also if “Run the storm” is tapped on the judge console at the same time', async () => {
  for (const used of [false, true]) {
    const { play, log, api, board } = theatre({ used })
    const storm = api.storm.getMockImplementation()!
    api.storm.mockImplementationOnce(async (sid, once) => {
      const [first] = await Promise.all([storm(sid, once), storm(sid, { idempotencyKey: stormKey(board) })])
      return first
    })
    await play()
    expect(log.filter((entry) => entry === 'storm')).toHaveLength(1)
    expect(api.storm).toHaveBeenCalledTimes(1)
  }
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

const lastWords = (said: Caption[]) => said.filter((c) => c.text.includes('accounted for')).map((c) => c.text)

test('the last words name the shelter in the answer to the delivery, not the one Maya was heading for before', async () => {
  const { play, said, api, board } = theatre()
  const deliver = api.deliver.getMockImplementation()!
  api.deliver.mockImplementation(async () => {
    board.claims[0]!.shelter_id = 'c' // rerouted once more, just before the tap
    return deliver()
  })
  await play()
  expect(lastWords(said)).toEqual([expect.stringContaining('15 blankets delivered to Shelter C')])
  expect(board.claims[0]!.status).toBe('DELIVERED')
})

test('Maya answers every open proposal before the delivery', async () => {
  const { play, said, log, api, board } = theatre()
  const accept = api.accept.getMockImplementation()!
  api.accept.mockImplementationOnce(async (...call) => {
    const answer = await accept(...call)
    board.reroutes.push({ ...board.reroutes[0]!, reroute_id: 'r2', from_shelter: 'b', to_shelter: 'c', status: 'PROPOSED' })
    return answer
  })
  await play()
  expect(log.slice(-4)).toEqual(['accept', 'accept', 'deliver', 'show judge'])
  expect(board.reroutes.map((r) => r.status)).toEqual(['ACCEPTED', 'ACCEPTED'])
  expect(lastWords(said)).toEqual([expect.stringContaining('delivered to Shelter C')])
})

test.each(['NOT_YOUR_CLAIM', 'BAD_STATE', 'CONTENTION'])('a delivery refused with %s stops the story', async (code) => {
  const { play, said, api } = theatre()
  api.deliver.mockRejectedValue(new ApiError(code, 'The delivery was refused.'))
  await expect(play()).rejects.toThrow('The delivery was refused.')
  expect(lastWords(said)).toEqual([])
})

test('the story ends well only if the delivery that was on the road from the start is DELIVERED on the board', async () => {
  const { play, said, api, board } = theatre()
  await play()
  expect(board.claims.find((c) => c.claim_id === 'seed-maya')!.status).toBe('DELIVERED')

  const broken = theatre()
  broken.api.deliver.mockImplementation(async () => ({ claim: { ...broken.board.claims[0]!, status: 'DELIVERED' } }) as never)
  await expect(broken.play()).rejects.toThrow('not marked as delivered')
  expect(lastWords(broken.said)).toEqual([])
  expect(lastWords(said)).toHaveLength(1)
  expect(api.deliver).toHaveBeenCalledTimes(1)
})

test('a proposal whose shelter filled up is not told as a no from Maya', async () => {
  const { play, said, api, board } = theatre()
  api.accept.mockImplementationOnce(async () => {
    board.reroutes[0]!.status = 'SUPERSEDED'
    board.reroutes.push({ ...board.reroutes[0]!, reroute_id: 'r2', to_shelter: 'c', status: 'PROPOSED' })
    throw new ApiError('TARGET_FILLED', 'That shelter has enough now.')
  })
  await play()
  expect(said.some((c) => c.text.includes('said no'))).toBe(false)
  expect(lastWords(said)).toEqual([expect.stringContaining('delivered to Shelter C')])
})

test('a storm that does not add up stops the story', async () => {
  const { play, api, log } = theatre()
  api.storm.mockResolvedValueOnce({ committed: 11, out_of_stock: 34, passed: false })
  await expect(play()).rejects.toThrow('didn’t add up')
  expect(log).not.toContain('claim')
})
