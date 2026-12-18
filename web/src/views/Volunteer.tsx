import { useMemo, useState } from 'react'
import { Map } from '../components/Map'
import { RerouteCard } from '../components/RerouteCard'
import { Button, Empty, Notice, SimulatedTag, StaleTag, Tag } from '../components/ui'
import { ApiError, api, plainMessage } from '../lib/api'
import { bestStock, IN_FLIGHT, isOpen, isStale, openReroute, sheltersInNeed } from '../lib/board'
import { useSession } from '../lib/session'
import { countdown, useClock } from '../lib/time'
import type { Board, Claim, Need, Shelter } from '../lib/types'
import { useAction } from '../lib/useAction'
import { amount, hubName, itemWord, shelterName } from '../lib/words'

export function Volunteer() {
  const { sid, board, actor, clockOffset } = useSession()
  const now = useClock() + clockOffset
  const { busy, outcome, run } = useAction()

  const mine = board.claims.filter((c) => c.volunteer_id === actor)
  const active = mine.filter((c) => IN_FLIGHT.includes(c.status))
  const finished = mine.filter((c) => !IN_FLIGHT.includes(c.status)).sort((a, b) => b.created_at.localeCompare(a.created_at))
  const waiting = board.reroutes.filter((r) => r.volunteer_id === actor && isOpen(r, now))
  const waitingIds = waiting.map((r) => r.reroute_id).join()
  // The clock ticks twice a second. The map only needs to redraw when a proposal comes or goes.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const onMap = useMemo(() => waiting, [waitingIds])

  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
      <section aria-labelledby="deliveries" className="grid gap-3">
        <h2 id="deliveries" className="text-2xl font-semibold">
          Your deliveries
        </h2>
        {outcome && <Notice problem={outcome.problem}>{outcome.text}</Notice>}
        {active.length === 0 && (
          <div className="rounded-box bg-dusk p-4 sm:p-5">
            <Empty>You’re not carrying anything. Choose a shelter below to help tonight.</Empty>
          </div>
        )}
        {active.map((claim) => {
          const reroute = openReroute(board, claim, now)
          if (!reroute) return <ClaimCard key={claim.claim_id} claim={claim} now={now} busy={busy} run={run} />
          return (
            <RerouteCard
              key={claim.claim_id}
              board={board}
              claim={claim}
              reroute={reroute}
              now={now}
              busy={busy}
              onAccept={() =>
                run('accept', async () => {
                  await api.accept(sid, actor, reroute.reroute_id)
                  return `Thank you. ${shelterName(board, reroute.to_shelter)} is expecting your ${amount(reroute.qty, reroute.sku)}.`
                })
              }
              onDecline={() =>
                run('decline', async () => {
                  await api.decline(sid, actor, reroute.reroute_id)
                  return `All right. Keep going to ${shelterName(board, reroute.from_shelter)}.`
                })
              }
            />
          )
        })}
        {finished.length > 0 && <Finished board={board} claims={finished.slice(0, 3)} />}
      </section>

      <div className="md:sticky md:top-4 md:col-start-2 md:row-span-2 md:row-start-1">
        <Map board={board} reroutes={onMap} />
      </div>

      <OpenNeeds board={board} now={now} busy={busy} run={run} />
    </div>
  )
}

type Run = ReturnType<typeof useAction>['run']

function ClaimCard({ claim, now, busy, run }: { claim: Claim; now: number; busy: string | null; run: Run }) {
  const { sid, board, actor } = useSession()
  const what = amount(claim.qty, claim.sku)
  const where = shelterName(board, claim.shelter_id)
  const hub = hubName(board, claim.hub_id)

  if (claim.status === 'CLAIMED') {
    const left = Date.parse(claim.lease_expires_at!) - now
    const key = `pickup-${claim.claim_id}`
    return (
      <article className="rounded-box bg-dusk p-4 sm:p-5">
        <div className="mb-4 flex items-start justify-between gap-4">
          <div>
            <h3 className="text-xl font-semibold">
              Pick up {what} at {hub}
            </h3>
            <p className="text-mist">For {where}</p>
            {claim.simulated && <SimulatedTag />}
          </div>
          <Deadline left={left} label="to pick up" />
        </div>
        <Button
          look="needsYou"
          className="w-full"
          busy={busy === key}
          disabled={busy !== null || left <= 0}
          onClick={() =>
            run(key, async () => {
              await api.pickup(sid, actor, claim.claim_id)
              return `Got it. Now take them to ${where}.`
            })
          }
        >
          {left > 0 ? 'I’ve picked them up' : 'Time ran out'}
        </Button>
      </article>
    )
  }

  const key = `deliver-${claim.claim_id}`
  const late = claim.status === 'OVERDUE'
  return (
    <article className="rounded-box bg-dusk p-4 sm:p-5">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <h3 className="text-xl font-semibold">
            Delivering to {where}
          </h3>
          <p className="text-mist">
            {what} from {hub}
            {claim.rerouted_from && `, first meant for ${shelterName(board, claim.rerouted_from)}`}
          </p>
          {claim.simulated && <SimulatedTag />}
        </div>
        {late ? <Tag lamp>Late</Tag> : <Deadline left={Date.parse(claim.delivery_due_at!) - now} label="to deliver" />}
      </div>
      <Button
        look={late ? 'needsYou' : 'main'}
        className="w-full"
        busy={busy === key}
        disabled={busy !== null}
        onClick={() =>
          run(key, async () => {
            await api.deliver(sid, actor, claim.claim_id)
            return `Delivered. ${what} reached ${where}. Thank you!`
          })
        }
      >
        Delivered
      </Button>
    </article>
  )
}

function Deadline({ left, label }: { left: number; label: string }) {
  return (
    <div className="shrink-0 text-right">
      <div className={`text-2xl leading-none font-bold tabular-nums ${left < 60_000 ? 'text-lamp' : ''}`}>{countdown(left)}</div>
      <div className="text-mist">{label}</div>
    </div>
  )
}

function Finished({ board, claims }: { board: Board; claims: Claim[] }) {
  return (
    <ul className="grid gap-1 px-1 text-mist" aria-label="Finished">
      {claims.map((claim) => (
        <li key={claim.claim_id}>
          {claim.status === 'DELIVERED'
            ? `✓ ${amount(claim.qty, claim.sku)} delivered to ${shelterName(board, claim.shelter_id)}`
            : `${amount(claim.qty, claim.sku)} went back on the board, because the pickup time ran out`}
        </li>
      ))}
    </ul>
  )
}

function OpenNeeds({ board, now, busy, run }: { board: Board; now: number; busy: string | null; run: Run }) {
  const entries = sheltersInNeed(board)
  return (
    <section aria-labelledby="needs" className="grid gap-3">
      <h2 id="needs" className="mt-2 text-2xl font-semibold">
        Shelters that need help
      </h2>
      {entries.length === 0 && (
        <div className="rounded-box bg-dusk p-4 sm:p-5">
          <Empty>Every shelter has what it asked for. New needs show up here by themselves.</Empty>
        </div>
      )}
      {entries.map(({ shelter, needs }) => (
        <article key={shelter.shelter_id} className="rounded-box bg-dusk p-4 sm:p-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <h3 className="text-xl font-semibold">{shelter.name}</h3>
            <div className="flex gap-2">
              {shelter.severity === 'CRITICAL' && <Tag lamp>Critical</Tag>}
              {isStale(shelter, now) && <StaleTag />}
            </div>
          </div>
          <ul>
            {needs.map((need) => (
              <NeedRow key={need.sku} shelter={shelter} need={need} busy={busy} run={run} />
            ))}
          </ul>
        </article>
      ))}
    </section>
  )
}

interface NeedRowProps {
  shelter: Shelter
  need: Need
  busy: string | null
  run: Run
}

/** One item a shelter needs, with one tap to take some of it there. */
function NeedRow({ shelter, need, busy, run }: NeedRowProps) {
  const { sid, board, actor } = useSession()
  const [wanted, setWanted] = useState(5)
  const stock = bestStock(board, need.sku)
  const most = Math.min(need.open_qty, stock?.available_qty ?? 0)
  const qty = Math.max(1, Math.min(wanted, most))
  const items = itemWord(need.sku, 2)
  const key = `claim-${need.shelter_id}-${need.sku}`

  const explain = (error: unknown) => {
    if (error instanceof ApiError && error.code === 'OUT_OF_STOCK') {
      const left = Number(error.live.available_qty ?? 0)
      return left > 0
        ? `Someone was faster. ${left} ${items} left at the hub, so try a smaller number.`
        : `Someone was faster. The hub has no ${items} left right now.`
    }
    if (error instanceof ApiError && error.code === 'NEED_FILLED') {
      return `${shelter.name} needs only ${Math.max(0, Number(error.live.open_qty ?? 0))} more now.`
    }
    return plainMessage(error)
  }

  return (
    <li className="mt-4 border-t border-rise pt-4 first:mt-1 first:border-0 first:pt-0">
      <p>
        Needs {amount(need.open_qty, need.sku)}
        <span className="text-mist">
          {stock ? `, ${stock.available_qty} left at ${hubName(board, stock.hub_id)}` : `. No ${items} left at the hub`}
        </span>
      </p>
      {stock && (
        <div className="mt-3 flex gap-2">
          <div className="flex items-center rounded-[10px] border border-line" role="group" aria-label={`How many ${items}`}>
            <Step label="Fewer" disabled={qty <= 1} onClick={() => setWanted(qty - 1)}>
              −
            </Step>
            <output className="w-8 text-center text-lg font-semibold tabular-nums">{qty}</output>
            <Step label="More" disabled={qty >= most} onClick={() => setWanted(qty + 1)}>
              +
            </Step>
          </div>
          <Button
            className="flex-1"
            busy={busy === key}
            disabled={busy !== null}
            onClick={() =>
              run(
                key,
                async () => {
                  await api.claim(sid, actor, { hub_id: stock.hub_id, shelter_id: shelter.shelter_id, sku: need.sku, qty })
                  return `${amount(qty, need.sku)} are set aside for you at ${hubName(board, stock.hub_id)}.`
                },
                explain,
              )
            }
          >
            Take {amount(qty, need.sku)}
          </Button>
        </div>
      )}
    </li>
  )
}

function Step({ label, children, ...rest }: { label: string; children: string; disabled: boolean; onClick: () => void }) {
  return (
    <button type="button" aria-label={label} className="size-12 text-2xl leading-none disabled:text-line" {...rest}>
      {children}
    </button>
  )
}
