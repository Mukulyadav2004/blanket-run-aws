import { expect, test } from 'vitest'
import { pause, singleFlight } from './flight'

test('a second start is refused until the first run has ended', () => {
  const flight = singleFlight()
  const first = flight.start()!
  expect(flight.start()).toBeNull()
  expect(first.aborted).toBe(false) // the refused start does not disturb the run
  flight.end(first)
  expect(flight.start()).not.toBeNull()
})

test('a stopped run is aborted, and its late end does not free the next run', () => {
  const flight = singleFlight()
  const first = flight.start()!
  flight.stop()
  expect(first.aborted).toBe(true)
  const second = flight.start()!
  flight.end(first)
  expect(flight.start()).toBeNull()
  expect(second.aborted).toBe(false)
})

test('stopping ends a pause at once', async () => {
  const flight = singleFlight()
  const waiting = pause(60_000, flight.start()!)
  flight.stop()
  await expect(waiting).rejects.toThrow()
})
