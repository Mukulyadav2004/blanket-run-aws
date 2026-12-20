import { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react'
import { plainMessage } from './api'
import { useSession } from './session'

interface Outcome {
  text: string
  problem: boolean
}

/**
 * Run work, unless something is already running. `held` is set before anything is awaited, so a second tap is
 * ignored even if it comes before React has drawn the button as busy.
 */
export async function exclusively(held: { current: boolean }, work: () => Promise<void>): Promise<void> {
  if (held.current) return
  held.current = true
  try {
    await work()
  } finally {
    held.current = false
  }
}

interface Lock {
  held: { current: boolean }
  /** The name of what is running. */
  busy: string | null
  setBusy: (name: string | null) => void
}

const TAKEN = { current: true }

/** While it is `taken` by something outside these panels, nothing in them can start. */
export function useLock(taken: string | null = null): Lock {
  const held = useRef(false)
  const [busy, setBusy] = useState<string | null>(null)
  return useMemo(() => ({ held: taken ? TAKEN : held, busy: busy ?? taken, setBusy }), [busy, taken])
}

/** Panels below this provider share one lock: while one of them is busy, the others wait. */
export const LockContext = createContext<Lock | null>(null)

/** Run one thing at a time, refresh the board afterwards, and say in plain words how it went. */
export function useAction() {
  const { refresh } = useSession()
  const own = useLock()
  const { held, busy, setBusy } = useContext(LockContext) ?? own
  const [outcome, setOutcome] = useState<Outcome | null>(null)

  const run = useCallback(
    (name: string, work: () => Promise<string | void>, explain: (error: unknown) => string = plainMessage) =>
      exclusively(held, async () => {
        setBusy(name)
        setOutcome(null)
        let result: Outcome | null = null
        try {
          const text = await work()
          if (text) result = { text, problem: false }
        } catch (error) {
          result = { text: explain(error), problem: true }
        } finally {
          await refresh().catch(() => undefined) // the next poll catches up
          setOutcome(result) // together with the board it talks about
          setBusy(null)
        }
      }),
    [refresh, held, setBusy],
  )
  return { busy, outcome, run }
}
