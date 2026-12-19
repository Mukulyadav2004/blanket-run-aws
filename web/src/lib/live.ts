/**
 * Live updates over AppSync Events. An event only says "this board changed", and the page then reads the board.
 * Whenever this is not connected, the page polls instead.
 */

import { uuid } from './uuid'

export interface EventsConfig {
  url: string
  key: string
}

/** Null when live updates are not set up, as in local mode. */
export function eventsConfig(env: Record<string, string | undefined> = import.meta.env ?? {}): EventsConfig | null {
  const { VITE_EVENTS_URL: url, VITE_EVENTS_KEY: key } = env
  return url && key ? { url, key } : null
}

const FIRST_RETRY_MS = 1000
const LAST_RETRY_MS = 30_000
const HANDSHAKE_MS = 10_000

interface Listener {
  onChange: () => void
  onStatus: (live: boolean) => void
}

/** Connecting only at first. After that, the page either hears of changes at once or polls. */
export type Connection = 'connecting' | 'live' | 'polling'

type Open = (url: string, protocols: string[]) => WebSocket

/** Listen to one session until the returned function is called. Reconnects by itself. */
export function listen(
  { url, key }: EventsConfig,
  sid: string,
  { onChange, onStatus }: Listener,
  open: Open = (address, protocols) => new WebSocket(address, protocols),
): () => void {
  const host = new URL(url).host
  const authorization = { host, 'x-api-key': key }
  const address = `wss://${host.replace('.appsync-api.', '.appsync-realtime-api.')}/event/realtime`
  let socket: WebSocket | null = null
  let timer: ReturnType<typeof setTimeout>
  let retryMs = FIRST_RETRY_MS
  let stopped = false

  function connect() {
    let silenceMs = HANDSHAKE_MS
    const current = (socket = open(address, ['aws-appsync-event-ws', `header-${base64url(JSON.stringify(authorization))}`]))

    const lost = () => {
      if (stopped || socket !== current) return
      socket = null
      clearTimeout(timer)
      onStatus(false)
      current.close()
      timer = setTimeout(connect, retryMs)
      retryMs = Math.min(LAST_RETRY_MS, retryMs * 2)
    }
    /** The server sends a sign of life regularly. Without one, the connection is dead, even if it looks open. */
    const heard = () => {
      clearTimeout(timer)
      timer = setTimeout(lost, silenceMs)
    }

    current.onopen = () => current.send(JSON.stringify({ type: 'connection_init' }))
    current.onclose = lost
    current.onerror = lost
    current.onmessage = ({ data }) => {
      if (stopped || socket !== current) return
      const message = JSON.parse(String(data))
      heard()
      switch (message.type) {
        case 'connection_ack':
          silenceMs = message.connectionTimeoutMs ?? 300_000
          current.send(JSON.stringify({ type: 'subscribe', id: uuid(), channel: `/sessions/${sid}`, authorization }))
          break
        case 'subscribe_success':
          retryMs = FIRST_RETRY_MS
          onStatus(true)
          break
        case 'data':
          onChange()
          break
        case 'connection_error':
        case 'subscribe_error':
          lost()
      }
    }
    heard()
  }

  connect()
  return () => {
    stopped = true
    clearTimeout(timer)
    socket?.close()
  }
}

const base64url = (text: string) => btoa(text).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
