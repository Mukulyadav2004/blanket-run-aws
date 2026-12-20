import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { claimsFor, claimsOf } from '../lib/board'
import type { Board, Claim } from '../lib/types'
import { ExpiredClaim } from './ExpiredClaim'

const claim = (claim_id: string, status: Claim['status'], minute: number, more: Partial<Claim> = {}) =>
  ({
    claim_id, status, volunteer_id: 'vol:rohit', hub_id: 'alpha', shelter_id: 'b', sku: 'BLANKET_WOOL', qty: 5, simulated: true,
    created_at: `2026-12-20T06:0${minute}:00Z`, ...more,
  }) as Claim
const ids = (claims: Claim[]) => claims.map((c) => c.claim_id)

const board = {
  hubs: [{ hub_id: 'alpha', name: 'Hub Alpha — Deccan collection point' }],
  shelters: [{ shelter_id: 'b', name: 'Swargate' }],
  claims: [
    claim('e1', 'EXPIRED', 1), claim('d1', 'DELIVERED', 2), claim('d2', 'DELIVERED', 3), claim('d3', 'DELIVERED', 4),
    claim('e2', 'EXPIRED', 5), claim('now', 'CLAIMED', 6), claim('other', 'EXPIRED', 7, { volunteer_id: 'vol:sana', shelter_id: 'c' }),
  ],
} as Board

test('an expired claim stays with its volunteer and its shelter, however much was delivered since', () => {
  const mine = claimsOf(board, 'vol:rohit')
  expect([ids(mine.active), ids(mine.expired), ids(mine.delivered)]).toEqual([['now'], ['e2', 'e1'], ['d3', 'd2', 'd1']])
  expect(ids(claimsFor(board, 'b'))).toEqual(['now', 'e2', 'e1'])
})

test('its card says Expired and where the stock went', () => {
  const text = renderToStaticMarkup(createElement(ExpiredClaim, { board, claim: board.claims[0]! })).replace(/<[^>]+>/g, '|')
  expect(text).toContain('5 blankets for Swargate')
  expect(text).toContain('|Expired|')
  expect(text).toContain('The pickup time ran out. They are back at Hub Alpha')
})
