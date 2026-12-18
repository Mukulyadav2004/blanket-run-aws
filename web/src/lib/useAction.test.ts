import { expect, test } from 'vitest'
import { exclusively } from './useAction'

test('a second tap in the same instant does nothing, and the next one after it works', async () => {
  const held = { current: false }
  let runs = 0
  const work = async () => {
    runs += 1
    await Promise.resolve()
  }
  await Promise.all([exclusively(held, work), exclusively(held, work)])
  expect(runs).toBe(1)
  await exclusively(held, work)
  expect(runs).toBe(2)
})

test('the lock opens again after a failure', async () => {
  const held = { current: false }
  await expect(exclusively(held, () => Promise.reject(new Error('boom')))).rejects.toThrow('boom')
  expect(held.current).toBe(false)
})
