import { afterEach, beforeEach, expect, test, vi } from 'vitest'

/** Open the app at this address, as a new visitor. The server gives out s1, s2, … */
async function visit(address: string) {
  vi.resetModules() // a new page load remembers nothing
  const page = new URL(address)
  vi.stubGlobal('location', page)
  vi.stubGlobal('history', { replaceState: (_state: null, _title: string, url: URL) => (page.href = url.href) })
  return { page, ...(await import('./session')) }
}

let created: number
beforeEach(() => {
  created = 0
  vi.stubGlobal('fetch', async (url: string, { method }: RequestInit) => {
    expect([method, new URL(url).pathname]).toEqual(['POST', '/sessions'])
    return new Response(JSON.stringify({ sid: `s${++created}` }), { status: 201 })
  })
})
afterEach(() => vi.unstubAllGlobals())

test.each(['https://blanket.example/', 'https://blanket.example/?as=judge', 'https://blanket.example/?s='])(
  '%s gives every visitor a new session',
  async (address) => {
    const sids = []
    for (let visitor = 0; visitor < 2; visitor++) {
      const { sharedSession, ownSession, page } = await visit(address)
      expect(sharedSession()).toBeNull()
      const [sid, again] = await Promise.all([ownSession(), ownSession()]) // React may mount twice
      expect(again).toBe(sid)
      expect(page.searchParams.get('s')).toBe(sid) // now the address can be shared
      sids.push(sid)
    }
    expect(sids).toEqual(['s1', 's2'])
  },
)

test('a shared link opens the session it names', async () => {
  const { sharedSession } = await visit('https://blanket.example/?s=abcd1234&as=vol:rohit')
  expect(sharedSession()).toBe('abcd1234')
  expect(created).toBe(0)
})
