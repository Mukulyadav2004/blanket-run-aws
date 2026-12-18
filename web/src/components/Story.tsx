import { useCallback, useEffect, useRef, useState } from 'react'
import { plainMessage } from '../lib/api'
import { useSession } from '../lib/session'
import { isFresh, playStory, STEPS, type Caption } from '../lib/story'
import { countdown, useClock } from '../lib/time'
import { Button } from './ui'

type Phase = 'idle' | 'playing' | 'done' | 'failed'
const CHAPTERS = ['Everyone at once', 'A pickup nobody makes', 'A van gets there first', 'Maya’s answer', 'Delivered']

/** A bar under the header that plays the demo on this board. While it plays, it stays in sight as you scroll. */
export function Story() {
  const { sid, board, refresh, setActor } = useSession()
  const [phase, setPhase] = useState<Phase>('idle')
  const [caption, setCaption] = useState<Caption>({ step: 1, text: '' })
  const look = useRef(refresh)
  look.current = refresh
  const stop = useRef<AbortController | null>(null)
  useEffect(() => () => stop.current?.abort(), [])

  const play = useCallback(async () => {
    stop.current?.abort()
    const { signal } = (stop.current = new AbortController())
    const check = () => signal.throwIfAborted()
    setPhase('playing')
    setCaption({ step: 1, text: 'Getting ready…' })
    try {
      await playStory({
        sid,
        look: async () => {
          check()
          const board = await look.current()
          check() // stopped while the answer was on its way
          return board
        },
        show: (actor) => {
          check()
          setActor(actor)
          window.scrollTo({ top: restingPlace() })
        },
        say: (next) => {
          check()
          setCaption(next)
        },
        sleep: (ms) => pause(ms, signal),
      })
      if (!signal.aborted) setPhase('done')
    } catch (error) {
      if (signal.aborted) return
      setCaption((last) => ({ step: last.step, text: plainMessage(error) }))
      setPhase('failed')
    }
  }, [sid, setActor])

  const close = () => {
    stop.current?.abort()
    setPhase('idle')
  }

  if (phase === 'idle') {
    return (
      <div className="border-b border-rise">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <p className="text-mist">
            New here? Watch one evening in two minutes.
            {!isFresh(board) && ' It starts this board over.'}
          </p>
          <Button className="w-full sm:w-auto" onClick={play}>
            ▶ Play the whole story
          </Button>
        </div>
      </div>
    )
  }

  return (
    <section aria-label="The story" className="sticky top-0 z-[1100] border-b border-line bg-rise">
      <div
        className={`mx-auto grid max-w-6xl gap-3 px-4 py-3 sm:grid-cols-[1fr_auto] sm:items-center sm:gap-6 ${
          phase === 'playing' ? 'grid-cols-[1fr_auto] items-center' : ''
        }`}
      >
        <div>
          <div className="mb-1.5 flex items-center gap-3">
            <span className="flex gap-1" aria-hidden="true">
              {CHAPTERS.map((chapter, index) => (
                <i key={chapter} className={`h-1.5 w-6 rounded-full ${index < caption.step ? 'bg-paper' : 'bg-line'}`} />
              ))}
            </span>
            <span className="text-sm text-mist">
              Step {caption.step} of {STEPS}
              <span className="hidden sm:inline">: {CHAPTERS[caption.step - 1]}</span>
            </span>
          </div>
          <p className="text-lg leading-snug font-semibold" role={phase === 'failed' ? 'alert' : 'status'}>
            {phase === 'failed' && 'The story stopped. '}
            {caption.text}
          </p>
        </div>
        <div className={`flex items-center gap-2 sm:flex-row sm:gap-3 ${phase === 'playing' ? 'flex-col' : ''}`}>
          {phase === 'playing' && caption.until && <Left until={caption.until} />}
          {phase === 'playing' ? (
            <Button look="quiet" onClick={close}>
              Stop
            </Button>
          ) : (
            <>
              <Button onClick={play}>{phase === 'failed' ? 'Try again' : 'Play again'}</Button>
              <Button look="quiet" onClick={close}>
                Close
              </Button>
            </>
          )}
        </div>
      </div>
    </section>
  )
}

/** On a phone, scroll past the header, so the caption and the card it talks about fit on one screen. */
function restingPlace(): number {
  const banner = document.getElementById('weather')
  return banner && window.innerWidth < 640 ? banner.offsetTop + banner.offsetHeight : 0
}

function Left({ until }: { until: number }) {
  const { clockOffset } = useSession()
  const left = until - (useClock() + clockOffset)
  return <span className="min-w-14 text-2xl font-bold tabular-nums">{countdown(left)}</span>
}

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal.aborted) return reject(signal.reason)
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', cancel)
      resolve()
    }, ms)
    const cancel = () => {
      clearTimeout(timer)
      reject(signal.reason)
    }
    signal.addEventListener('abort', cancel, { once: true })
  })
}
