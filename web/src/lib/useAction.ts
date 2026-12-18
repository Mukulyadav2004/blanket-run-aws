import { useCallback, useState } from 'react'
import { plainMessage } from './api'
import { useSession } from './session'

interface Outcome {
  text: string
  problem: boolean
}

/** Run one thing at a time, refresh the board afterwards, and say in plain words how it went. */
export function useAction() {
  const { refresh } = useSession()
  const [busy, setBusy] = useState<string | null>(null)
  const [outcome, setOutcome] = useState<Outcome | null>(null)

  const run = useCallback(
    async (name: string, work: () => Promise<string | void>, explain: (error: unknown) => string = plainMessage) => {
      setBusy(name)
      setOutcome(null)
      try {
        const text = await work()
        if (text) setOutcome({ text, problem: false })
      } catch (error) {
        setOutcome({ text: explain(error), problem: true })
      } finally {
        await refresh().catch(() => undefined) // the next poll catches up
        setBusy(null)
      }
    },
    [refresh],
  )
  return { busy, outcome, run, dismiss: useCallback(() => setOutcome(null), []) }
}
