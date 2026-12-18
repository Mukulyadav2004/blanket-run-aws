import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ApiError, api, plainMessage } from './api'
import { readParam, writeParam } from './persona'
import type { Board } from './types'

const POLL_MS = 3000

interface SessionState {
  sid: string
  board: Board
  actor: string
  setActor: (actor: string) => void
  /** Fetch the board now and return it. */
  refresh: () => Promise<Board>
  /** The last poll failed. The board shown may be behind. */
  offline: boolean
  /** Server time minus this device's time. */
  clockOffset: number
}

const SessionContext = createContext<SessionState | null>(null)

export function useSession(): SessionState {
  const state = useContext(SessionContext)
  if (!state) throw new Error('useSession needs a SessionProvider')
  return state
}

// One session per page load, even if React mounts the provider twice.
let creating: Promise<string> | null = null

function ownSession(): Promise<string> {
  creating ??= api.createSession().then(({ sid }) => {
    writeParam('s', sid)
    return sid
  })
  creating.catch(() => (creating = null))
  return creating
}

interface Fallbacks {
  children: ReactNode
  loading: ReactNode
  failed: (message: string, retry: () => void) => ReactNode
  missing: (startNew: () => void) => ReactNode
}

export function SessionProvider({ children, loading, failed, missing }: Fallbacks) {
  const [sid, setSid] = useState(() => readParam('s'))
  const [actor, setActorState] = useState(() => readParam('as') ?? 'vol:maya')
  const [board, setBoard] = useState<Board | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const clockOffset = useRef(-Infinity)
  const latest = useRef(0)
  const shown = useRef(0)

  const setActor = useCallback((next: string) => {
    writeParam('as', next)
    setActorState(next)
  }, [])

  const load = useCallback(async (): Promise<Board> => {
    const request = ++latest.current
    const fresh = await api.board(sid!, actor)
    // server_time is cut to whole seconds and is older by the trip here, so the largest offset is the best one.
    clockOffset.current = Math.max(clockOffset.current, Date.parse(fresh.server_time) - Date.now())
    if (request > shown.current) {
      // Answers can overtake each other. Never go back to an older one.
      shown.current = request
      setBoard(fresh)
      setError(null)
    }
    return fresh
  }, [sid, actor])

  useEffect(() => {
    if (sid) return
    let cancelled = false
    ownSession().then(
      (created) => !cancelled && setSid(created),
      (reason) => !cancelled && setError(reason),
    )
    return () => {
      cancelled = true
    }
  }, [sid, attempt])

  useEffect(() => {
    if (!sid) return
    let timer: ReturnType<typeof setTimeout>
    let stopped = false
    const poll = async () => {
      if (!document.hidden) await load().catch((reason) => !stopped && setError(reason))
      if (!stopped) timer = setTimeout(poll, POLL_MS)
    }
    const onVisible = () => {
      if (!document.hidden) load().catch(setError)
    }
    void poll()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [sid, load, attempt])

  const state = useMemo(
    () =>
      sid && board
        ? { sid, board, actor, setActor, refresh: load, offline: error !== null, clockOffset: clockOffset.current }
        : null,
    [sid, board, actor, setActor, load, error],
  )

  if (error instanceof ApiError && error.code === 'SESSION_NOT_FOUND') {
    return missing(() => {
      creating = null
      setError(null)
      setBoard(null)
      setSid(null)
    })
  }
  if (state) return <SessionContext.Provider value={state}>{children}</SessionContext.Provider>
  if (error) {
    return failed(plainMessage(error), () => {
      setError(null)
      setAttempt((n) => n + 1)
    })
  }
  return loading
}
