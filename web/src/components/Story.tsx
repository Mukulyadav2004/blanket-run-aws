import { useCallback, useEffect, useRef, useState } from 'react'
import { plainMessage } from '../lib/api'
import { pause, singleFlight } from '../lib/flight'
import { useSession } from '../lib/session'
import { isFresh, playStory, STEPS, type Caption } from '../lib/story'
import { countdown, useClock } from '../lib/time'
import { Scoreboard } from './Scoreboard'
import { Button } from './ui'

/** A second tap that comes this soon was meant for Play, whose place Stop has just taken. */
const DOUBLE_TAP_MS = 600

type Phase = 'idle' | 'playing' | 'done' | 'failed'
const CHAPTERS = ['Everyone at once', 'A pickup nobody makes', 'A van gets there first', 'Maya’s answer', 'Delivered']

/** A bar under the header that plays the demo on this board. While it plays, it stays in sight as you scroll. */
export function Story() {
  const { sid, board, refresh, setActor, setPlaying } = useSession()
  const [phase, setPhase] = useState<Phase>('idle')
  const [caption, setCaption] = useState<Caption>({ step: 1, text: '' })
  const [played, setPlayed] = useState('')
  const look = useRef(refresh)
  look.current = refresh
  const bar = useStoryBar()
  const [flight] = useState(singleFlight)
  const startedAt = useRef(0)
  useEffect(() => flight.stop, [flight])
  useEffect(() => setPlaying(phase === 'playing'), [phase, setPlaying])

  const play = useCallback(async () => {
    const signal = flight.start()
    if (!signal) return // already playing
    startedAt.current = Date.now()
    const check = () => signal.throwIfAborted()
    setPhase('playing')
    setCaption({ step: 1, text: 'Getting ready…' })
    try {
      const round = await playStory({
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
        signal,
      })
      if (signal.aborted) return
      setPlayed(round)
      setPhase('done')
    } catch (error) {
      if (signal.aborted) return
      setCaption((last) => ({ step: last.step, text: plainMessage(error) }))
      setPhase('failed')
    } finally {
      flight.end(signal)
    }
  }, [sid, setActor, flight])

  const close = () => {
    if (phase === 'playing' && Date.now() - startedAt.current < DOUBLE_TAP_MS) return
    flight.stop()
    setPhase('idle')
  }

  // The last words are about the round that was played. Another page may have started the board over since.
  if (phase === 'idle' || (phase === 'done' && board.round_id !== played)) {
    return (
      <div className="border-b border-rise">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-3">
          <p className="text-mist">
            New here? Watch one evening in a minute and a half.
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
    <section ref={bar} aria-label="The story" className="sticky top-0 z-[1100] border-b border-line bg-rise">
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
          {phase === 'done' && <Scoreboard board={board} />}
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

/** Tells the rest of the page how much of its top the bar covers, as --story-bar. Nothing while there is no bar. */
function useStoryBar() {
  return useCallback((bar: HTMLElement | null) => {
    if (!bar) return
    const { style } = document.documentElement
    const measure = () => style.setProperty('--story-bar', `${bar.offsetHeight}px`)
    const resized = new ResizeObserver(measure)
    resized.observe(bar)
    measure()
    return () => {
      resized.disconnect()
      style.removeProperty('--story-bar')
    }
  }, [])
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
