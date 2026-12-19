import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { eventsConfig, listen } from './live'

const CONFIG = { url: 'https://abc.appsync-api.ap-southeast-2.amazonaws.com/event', key: 'da2-test' }

class FakeSocket {
  sent: Record<string, unknown>[] = []
  closed = false
  onopen = () => {}
  onclose = () => {}
  onerror = () => {}
  onmessage = (_: { data: string }) => {}
  constructor(
    readonly url: string,
    readonly protocols: string[],
  ) {}
  send = (text: string) => this.sent.push(JSON.parse(text))
  close = () => (this.closed = true)
  says = (message: object) => this.onmessage({ data: JSON.stringify(message) })
  connects = () => {
    this.onopen()
    this.says({ type: 'connection_ack', connectionTimeoutMs: 60_000 })
    this.says({ type: 'subscribe_success' })
  }
}

function start() {
  const sockets: FakeSocket[] = []
  const statuses: boolean[] = []
  const onChange = vi.fn()
  const stop = listen(CONFIG, 'abcd1234', { onChange, onStatus: (live) => statuses.push(live) }, (url, protocols) => {
    const socket = new FakeSocket(url, protocols)
    sockets.push(socket)
    return socket as unknown as WebSocket
  })
  return { sockets, statuses, onChange, stop }
}

beforeEach(() => void vi.useFakeTimers())
afterEach(() => void vi.useRealTimers())

test('live updates need both the address and the key', () => {
  expect(eventsConfig({})).toBeNull()
  expect(eventsConfig({ VITE_EVENTS_URL: CONFIG.url })).toBeNull()
  expect(eventsConfig({ VITE_EVENTS_URL: CONFIG.url, VITE_EVENTS_KEY: 'k' })).toEqual({ url: CONFIG.url, key: 'k' })
})

test('it connects as AppSync Events expects, and is live only once subscribed', () => {
  const { sockets, statuses, onChange } = start()
  const socket = sockets[0]!
  expect(socket.url).toBe('wss://abc.appsync-realtime-api.ap-southeast-2.amazonaws.com/event/realtime')
  expect(socket.protocols[0]).toBe('aws-appsync-event-ws')
  const header = socket.protocols[1]!.replace('header-', '')
  expect(header).toMatch(/^[A-Za-z0-9_-]+$/)
  const authorization = { host: 'abc.appsync-api.ap-southeast-2.amazonaws.com', 'x-api-key': 'da2-test' }
  expect(JSON.parse(atob(header.replace(/-/g, '+').replace(/_/g, '/')))).toEqual(authorization)

  socket.onopen()
  socket.says({ type: 'connection_ack', connectionTimeoutMs: 60_000 })
  expect(socket.sent).toEqual([
    { type: 'connection_init' },
    { type: 'subscribe', id: expect.any(String), channel: '/sessions/abcd1234', authorization },
  ])
  expect(statuses).toEqual([])
  socket.says({ type: 'subscribe_success' })
  expect(statuses).toEqual([true])
  socket.says({ type: 'data', event: ['{"changed": true}'] })
  expect(onChange).toHaveBeenCalledTimes(1)
})

test('a lost connection goes back to polling and reconnects, more slowly each time', () => {
  const { sockets, statuses } = start()
  sockets[0]!.connects()
  sockets[0]!.onclose()
  expect(statuses).toEqual([true, false])
  vi.advanceTimersByTime(1000)
  expect(sockets).toHaveLength(2)
  sockets[1]!.onclose()
  vi.advanceTimersByTime(1999)
  expect(sockets).toHaveLength(2)
  vi.advanceTimersByTime(1)
  sockets[2]!.connects()
  expect(statuses.at(-1)).toBe(true)
})

test('silence counts as a lost connection, and a keep-alive prevents it', () => {
  const { sockets, statuses } = start()
  sockets[0]!.connects()
  vi.advanceTimersByTime(50_000)
  sockets[0]!.says({ type: 'ka' })
  vi.advanceTimersByTime(50_000)
  expect(statuses).toEqual([true])
  vi.advanceTimersByTime(10_000)
  expect(statuses).toEqual([true, false])
  expect(sockets[0]!.closed).toBe(true)
})

test('a refused subscription is retried, never shown as live', () => {
  const { sockets, statuses } = start()
  sockets[0]!.onopen()
  sockets[0]!.says({ type: 'connection_ack' })
  sockets[0]!.says({ type: 'subscribe_error', errors: [{ errorType: 'UnauthorizedException' }] })
  expect(statuses).toEqual([false])
  vi.advanceTimersByTime(1000)
  expect(sockets).toHaveLength(2)
})

test('after stopping, nothing reconnects', () => {
  const { sockets, statuses, stop } = start()
  sockets[0]!.connects()
  stop()
  sockets[0]!.onclose()
  vi.advanceTimersByTime(120_000)
  expect(sockets).toHaveLength(1)
  expect(statuses).toEqual([true])
})
