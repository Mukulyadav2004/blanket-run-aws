/** At most one run at a time. A second start is refused until the first run has ended or was stopped. */
export interface Flight {
  /** The signal that ends this run, or null if one is already under way. */
  start: () => AbortSignal | null
  end: (signal: AbortSignal) => void
  stop: () => void
}

export function singleFlight(): Flight {
  let current: AbortController | null = null
  return {
    start() {
      if (current) return null
      current = new AbortController()
      return current.signal
    },
    end(signal) {
      // A run that was stopped may end after the next one has started.
      if (current?.signal === signal) current = null
    },
    stop() {
      current?.abort()
      current = null
    },
  }
}

/** Wait, but stop waiting at once when the signal says so. */
export function pause(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason)
    const cancel = () => {
      clearTimeout(timer)
      reject(signal!.reason)
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener('abort', cancel)
      resolve()
    }, ms)
    signal?.addEventListener('abort', cancel, { once: true })
  })
}
