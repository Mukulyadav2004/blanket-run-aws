import { useEffect, useRef } from 'react'
import { countdown } from '../lib/time'
import type { Board, Claim, Reroute } from '../lib/types'
import { amount, shelterName, writtenBy } from '../lib/words'
import { Button, SimulatedTag, StaleTag, Tag } from './ui'

interface Props {
  board: Board
  claim: Claim
  reroute: Reroute
  now: number
  busy: string | null
  onAccept: () => void
  onDecline: () => void
}

/** The one moment the app interrupts a volunteer: the shelter they are heading to is full. */
export function RerouteCard({ board, claim, reroute, now, busy, onAccept, onDecline }: Props) {
  const from = shelterName(board, reroute.from_shelter)
  const to = shelterName(board, reroute.to_shelter)
  const card = useRef<HTMLElement>(null)
  useEffect(() => {
    card.current?.scrollIntoView({ block: 'nearest' }) // the question and both answers, without any scrolling
  }, [reroute.reroute_id])
  return (
    <article ref={card} className="rounded-box border-2 border-lamp bg-dusk p-4 sm:p-5">
      <p className="text-mist">{from} has enough now.</p>
      <h3 className="mt-1 text-2xl font-bold">
        Take your {amount(reroute.qty, reroute.sku)} to {to}?
      </h3>
      <blockquote className="mt-3 rounded-[10px] bg-rise px-4 py-3 text-lg">{reroute.volunteer_message}</blockquote>
      <p className="mt-1 mb-3 text-sm text-mist">Message in Hinglish, as volunteers here write</p>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <span className="mr-1 font-semibold">
          {reroute.detour_km > 0 ? `About ${reroute.detour_km.toFixed(1)} km extra` : 'No extra distance'}
        </span>
        <Tag>Message: {writtenBy(reroute.decision_source)}</Tag>
        {reroute.stale && <StaleTag />}
        {claim.simulated && <SimulatedTag />}
      </div>
      <div className="grid gap-2 sm:grid-cols-2">
        <Button look="needsYou" busy={busy === `accept-${reroute.reroute_id}`} disabled={busy !== null} onClick={onAccept}>
          Yes, take them there
        </Button>
        <Button look="quiet" busy={busy === `decline-${reroute.reroute_id}`} disabled={busy !== null} onClick={onDecline}>
          No, keep going to {from.split(' ')[0]}
        </Button>
      </div>
      <p className="mt-3 text-mist tabular-nums">Open for {countdown(Date.parse(reroute.expires_at) - now)}</p>
    </article>
  )
}
