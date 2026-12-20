import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { ApiError, api, plainMessage } from './api'
import { isFromEarlier } from './board'
import { eventsConfig, listen, type Connection } from './live'
import { actorFrom, readParam, writeParam } from './persona'
import type { Board } from './types'

const POLL_MS = 3000
/** While events arrive, polling only covers what they do not announce, such as the weather. */
const LIVE_POLL_MS = 15_000
/** Events come in bursts. Read the board once per burst. */
const GATHER_MS = 250

interface SessionState {
  sid: string
  board: Board
  actor: string
  setActor: (actor: string) => void
  /** Fetch the board now and return it. */
  refresh: () => Promise<Board>
  /** The last poll failed. The board shown may be behind. */
  offline: boolean
  /** How the page hears about changes. */
  connection: Connection
  /** This board is from earlier, and the visitor has not said yet what to do with it. */
  earlier: boolean
  /** Go on with this old board. */
  keepBoard: () => void
  /** Leave this board as it is, and open a new one. */
  startFresh: () => void
  /** The story is playing. Until it ends, nobody else starts anything from the judge view. */
  playing: boolean
  setPlaying: (playing: boolean) => void
  /** Server time minus this device's time. */
  clockOffset: number
}

const SessionContext = createContext<SessionState | null>(null)

export function useSession(): SessionState {
  const state = useContext(SessionContext)
  if (!state) throw new Error('useSession needs a SessionProvider')
  return state
}

/** The session a shared link names with ?s=. The bare address names none, and then the visitor gets an own one. */
export const sharedSession = (): string | null => readParam('s') || null

// One session per page load, even if React mounts the provider twice.
let creating: Promise<string> | null = null

export function ownSession(): Promise<string> {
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
  const [sid, setSid] = useState(sharedSession)
  const [actor, setActorState] = useState(() => actorFrom(readParam('as')))
  const [board, setBoard] = useState<Board | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [attempt, setAttempt] = useState(0)
  const [connection, setConnection] = useState<Connection>(() => (eventsConfig() ? 'connecting' : 'polling'))
  const live = connection === 'live'
  const [playing, setPlaying] = useState(false)
  const [kept, setKept] = useState<string | null>(null)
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

  const latestLoad = useRef(load)
  latestLoad.current = load
  useEffect(() => {
    const config = eventsConfig()
    if (!sid || !config) return
    let gathering: ReturnType<typeof setTimeout> | undefined
    const stop = listen(config, sid, {
      onStatus: (connected) => setConnection(connected ? 'live' : 'polling'),
      onChange: () => {
        gathering ??= setTimeout(() => {
          gathering = undefined
          if (!document.hidden) latestLoad.current().catch(setError) // a hidden page reads the board when it is shown
        }, GATHER_MS)
      },
    })
    return () => {
      stop()
      clearTimeout(gathering)
      setConnection('connecting')
    }
  }, [sid])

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
      if (!stopped) timer = setTimeout(poll, live ? LIVE_POLL_MS : POLL_MS)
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
    // Reads the board at once when the connection comes or goes, so nothing in between is missed.
  }, [sid, load, attempt, live])

  const keepBoard = useCallback(() => setKept(sid), [sid])
  const startFresh = useCallback(() => {
    creating = null
    setError(null)
    setBoard(null)
    setSid(null)
  }, [])

  const state = useMemo(
    () =>
      sid && board?.sid === sid // a slow answer may still bring the board that was shown before
        ? {
            sid,
            board,
            actor,
            setActor,
            refresh: load,
            offline: error !== null,
            connection,
            earlier: kept !== sid && isFromEarlier(board),
            keepBoard,
            startFresh,
            playing,
            setPlaying,
            clockOffset: clockOffset.current,
          }
        : null,
    [sid, board, actor, setActor, load, error, connection, kept, keepBoard, startFresh, playing],
  )

  if (error instanceof ApiError && error.code === 'SESSION_NOT_FOUND') {
    return missing(startFresh)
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
