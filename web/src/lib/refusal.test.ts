import { expect, test } from 'vitest'
import { ApiError } from './api'
import { claimRefused } from './refusal'

test.each([
  ['OUT_OF_STOCK', { available_qty: 1 }, 'Someone was faster. 1 blanket left at the hub, so try a smaller number.'],
  ['OUT_OF_STOCK', { available_qty: 3 }, 'Someone was faster. 3 blankets left at the hub, so try a smaller number.'],
  ['OUT_OF_STOCK', { available_qty: 0 }, 'Someone was faster. The hub has no blankets left right now.'],
  ['NEED_FILLED', { open_qty: 2 }, 'Swargate needs only 2 more now.'],
  ['NEED_FILLED', { open_qty: 0 }, 'Swargate needs no more blankets now.'],
  ['NEED_FILLED', { open_qty: -5 }, 'Swargate needs no more blankets now.'],
  ['CONTENTION', {}, 'From the server.'],
])('%s %o', (code, live, text) => {
  expect(claimRefused(new ApiError(code, 'From the server.', live), 'Swargate', 'BLANKET_WOOL')).toBe(text)
})
