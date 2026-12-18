import { expect, test, vi } from 'vitest'
import { playStory, type Caption } from './story'
import type { Board } from './types'

const at = (seconds: number) => new Date(Date.UTC(2026, 11, 18, 12, 0, seconds)).toISOString()

/** A small stand-in for the backend: the claim expires, and the van leads to a proposal. */
function theatre({ used = false, expires = true, viewerAnswers = '' } = {}) {
  const board = {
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
  const api = {
    reset: vi.fn(async () => {
      log.push('reset')
      board.storm = null
      return { sid: 's' }
    }),
    storm: vi.fn(async () => {
      log.push('storm')
      return { committed: 10, out_of_stock: 35, passed: true }
    }),
    claim: vi.fn(async (_sid: string, actor: string, plan: object) => {
      log.push('claim')
      const claim = { ...plan, claim_id: 'c', volunteer_id: actor, status: 'CLAIMED', created_at: at(0), lease_expires_at: at(60) }
      board.claims.push(claim as never)
      return { claim }
    }),
    setNeed: vi.fn(async () => {
      log.push('van')
      const status = viewerAnswers || 'PROPOSED'
      board.reroutes.push({
        reroute_id: 'r', claim_id: 'seed-maya', volunteer_id: 'vol:maya', from_shelter: 'a', to_shelter: 'b', sku: 'BLANKET_WOOL', qty: 15, status,
      } as never)
      return {}
    }),
    accept: vi.fn(async () => {
      log.push('accept')
      board.reroutes[0]!.status = 'ACCEPTED'
      board.claims[0]!.shelter_id = 'b'
      return {}
    }),
    deliver: vi.fn(async () => {
      log.push('deliver')
      board.claims[0]!.status = 'DELIVERED'
      return {}
    }),
  }
  const play = () =>
    playStory({
      sid: 's',
      look: async () => {
        const made = board.claims[1]
        if (made && expires && ++looks > 3) made.status = 'EXPIRED'
        return board
      },
      show: (actor) => log.push(`show ${actor}`),
      say: (caption) => said.push(caption),
      sleep: async () => undefined,
      api: api as never,
    })
  return { play, log, said, api }
}

test('a fresh board plays storm, abandoned pickup, van, accept and delivery, each on the right screen', async () => {
  const { play, log, said } = theatre()
  await play()
  expect(log).toEqual([
    'show judge', 'storm', 'show vol:rohit', 'claim', 'show desk:a', 'van', 'show vol:maya', 'accept', 'deliver',
    'show judge',
  ])
  expect([...new Set(said.map((c) => c.step))]).toEqual([1, 2, 3, 4, 5])
  expect(said.at(-1)!.text).toContain('15 blankets delivered to Shelter B')
})

test('a board that was used before is reset first', async () => {
  const { play, log } = theatre({ used: true })
  await play()
  expect(log.slice(0, 3)).toEqual(['show judge', 'reset', 'storm'])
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
