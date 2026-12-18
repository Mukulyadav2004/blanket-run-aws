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
    },
    [refresh],
  )
  return { busy, outcome, run, dismiss: useCallback(() => setOutcome(null), []) }
}
