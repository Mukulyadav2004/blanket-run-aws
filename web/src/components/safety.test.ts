import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import type { Board, Safety } from '../lib/types'
import { Conservation } from './Conservation'
import { Scoreboard } from './Scoreboard'

const board = (safety?: Partial<Safety>, refused = 35) =>
  ({
    hubs: [],
    tally: { oversells_refused: { total: refused, simulated: refused } },
    safety: safety && {
      checks: [1, 2, 3, 4].map((invariant) => ({ invariant, ok: true, detail: '' })),
      balance: [{ sku: 'BLANKET_WOOL', started: 50, available: 30, claimed: 5, delivered: 15 }],
      lost: 0,
      double_claims: 0,
      ...safety,
    },
  }) as unknown as Board
const show = (part: (props: { board: Board }) => ReactNode, of: Board) =>
  renderToStaticMarkup(createElement(part, { board: of })).replace(/<!-- -->/g, '').replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()

test('the scoreboard shows the numbers of the server, good or bad', () => {
  expect(show(Scoreboard, board({}))).toBe('0 double claims · 0 blankets lost · 35 refused cleanly')
  expect(show(Scoreboard, board({ lost: 3, double_claims: 1 }, 2))).toBe('1 double claim · 3 blankets lost · 2 refused cleanly')
  expect(show(Scoreboard, board())).toBe('')
})

test('the balance adds up, and says so only if every check passed', () => {
  const good = show(Conservation, board({}))
  expect(good).toContain('30 available + 5 claimed + 15 delivered = 50 Started with 50')
  expect(good).toContain('✓ Adds up')
  const checks = [{ invariant: 1, ok: false, detail: 'buckets sum to 47' }]
  const bad = show(Conservation, board({ checks, lost: 3 }))
  expect(bad).toContain('✗ Does not add up')
  expect(bad).toContain('buckets sum to 47')
})
