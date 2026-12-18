import { expect, test } from 'vitest'
import { ago, countdown } from './time'

test.each([
  [59_001, '1:00'],
  [9_000, '0:09'],
  [1, '0:01'],
  [0, '0:00'],
  [-5_000, '0:00'],
  [(5 * 60 + 59) * 60_000, '5 h 59 min'],
])('countdown(%i) is %s', (ms, text) => expect(countdown(ms)).toBe(text))

test.each([
  [10_000, 'just now'],
  [130_000, '2 min ago'],
  [5 * 3_600_000, '5 h ago'],
])('ago(%i) is %s', (ms, text) => expect(ago(ms)).toBe(text))
