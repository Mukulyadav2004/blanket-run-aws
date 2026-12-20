import { expect, test } from 'vitest'
import { bestStock, isFromEarlier, isOpen, isStale, noShowClaim, openNeeds, sheltersInNeed, stormKey } from './board'
import type { Board, Need, Reroute, Shelter } from './types'

const NOW = Date.parse('2026-12-18T12:00:00Z')
const shelter = (id: string, severity: Shelter['severity'], updated = '2026-12-18T11:00:00Z') =>
  ({ shelter_id: id, name: id, severity, need_updated_at: updated }) as Shelter
const need = (id: string, open_qty: number) => ({ shelter_id: id, sku: 'BLANKET_WOOL', open_qty }) as Need

test('critical shelters come first, then the largest need; full and storm shelters are left out', () => {
  const board = {
    shelters: [shelter('a', 'NORMAL'), shelter('b', 'CRITICAL'), shelter('c', 'NORMAL'), shelter('full', 'CRITICAL')],
    needs: [need('a', 5), need('b', 2), need('c', 9), need('full', -3), need('storm-1', 90)],
  } as Board
  expect(openNeeds(board).map((n) => n.shelter.shelter_id)).toEqual(['b', 'c', 'a'])
})

test('storm stock is never offered to volunteers', () => {
  const stock = (hub_id: string, available_qty: number) => ({ hub_id, sku: 'BLANKET_WOOL', available_qty })
  const board = { stock: [stock('storm-1', 50), stock('alpha', 3), stock('empty', 0)] } as Board
  expect(bestStock(board, 'BLANKET_WOOL')?.hub_id).toBe('alpha')
  expect(bestStock(board, 'JACKET_CHILD')).toBeUndefined()
})

test('a need is stale after four hours', () => {
  expect(isStale(shelter('a', 'NORMAL', '2026-12-18T08:00:00Z'), NOW)).toBe(false)
  expect(isStale(shelter('a', 'NORMAL', '2026-12-18T07:59:00Z'), NOW)).toBe(true)
})

test('a proposal is open until it is answered or runs out', () => {
  const proposal = { status: 'PROPOSED', expires_at: '2026-12-18T12:00:01Z' } as Reroute
  expect(isOpen(proposal, NOW)).toBe(true)
  expect(isOpen(proposal, NOW + 1000)).toBe(false)
  expect(isOpen({ ...proposal, status: 'ACCEPTED' }, NOW)).toBe(false)
})

test('the no-show claim never asks for more than is needed or left, and is marked as simulated', () => {
  const board = {
    shelters: [shelter('a', 'NORMAL'), shelter('b', 'CRITICAL')],
    needs: [need('a', 9), need('b', 4)],
    stock: [{ hub_id: 'alpha', sku: 'BLANKET_WOOL', available_qty: 3 }],
  } as Board
  expect(noShowClaim(board)).toMatchObject({ shelter_id: 'b', qty: 3, simulated: true })
  expect(noShowClaim({ ...board, stock: [] })).toBeNull()
})

test('a shelter that needs two things is listed once', () => {
  const jackets = { ...need('b', 8), sku: 'JACKET_CHILD' }
  const board = {
    shelters: [shelter('a', 'NORMAL'), shelter('b', 'CRITICAL')],
    needs: [need('a', 9), need('b', 4), jackets],
  } as Board
  expect(sheltersInNeed(board).map((e) => [e.shelter.shelter_id, e.needs.map((n) => n.open_qty)])).toEqual([
    ['b', [8, 4]],
    ['a', [9]],
  ])
})

test('a board is from earlier once nobody has touched it for 30 minutes', () => {
  const board = (last_activity_at: string) => ({ server_time: '2026-12-18T12:00:00Z', last_activity_at }) as Board
  expect(isFromEarlier(board('2026-12-18T11:30:00Z'))).toBe(false)
  expect(isFromEarlier(board('2026-12-18T11:29:59Z'))).toBe(true)
})

test('a storm has one key until its report is there, and every round and every further storm has its own', () => {
  const board = (round_id: string, run_id?: string) => ({ round_id, storm: run_id ? { run_id } : null }) as Board
  expect(stormKey(board('r1'))).toBe(stormKey(board('r1')))
  const keys = [board('r1'), board('r2'), board('r1', 'run1'), board('r1', 'run2')].map(stormKey)
  expect(new Set(keys).size).toBe(4)
})
