import { afterEach, expect, test, vi } from 'vitest'
import { uuid } from './uuid'

afterEach(() => vi.unstubAllGlobals())

test('ids are valid and different, also where the browser has no randomUUID', () => {
  const real = crypto
  for (const randomUUID of [() => real.randomUUID(), undefined]) {
    vi.stubGlobal('crypto', { randomUUID, getRandomValues: (bytes: Uint8Array<ArrayBuffer>) => real.getRandomValues(bytes) })
    const ids = Array.from({ length: 50 }, uuid)
    expect(new Set(ids).size).toBe(50)
    for (const id of ids) expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
  }
})
