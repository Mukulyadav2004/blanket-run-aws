import { useState, type FormEvent } from 'react'
import { Button, Empty, Notice, Panel, SimulatedTag, StaleTag, Tag } from '../components/ui'
import { claimsFor, isStale, openReroute } from '../lib/board'
import { editNeed, findNeed, MOST_REQUESTED, needExactly, needMet, needMore, unchanged, type Change } from '../lib/needs'
import { shelterOf } from '../lib/persona'
import { useSession } from '../lib/session'
import { ago, useClock } from '../lib/time'
import type { Board, Claim, Need, Severity } from '../lib/types'
import { useAction } from '../lib/useAction'
import { amount, itemWord, shelterName, volunteerName } from '../lib/words'

const MORE = 5

interface Undo {
  need: Need
  text: string
}

export function ShelterDesk() {
  const { sid, board, actor, clockOffset, refresh } = useSession()
  const now = useClock() + clockOffset
  const { busy, outcome, run } = useAction()
  const [undo, setUndo] = useState<Undo | null>(null)

  const shelter = board.shelters.find((s) => s.shelter_id === shelterOf(actor))!
  const needs = board.needs.filter((n) => n.shelter_id === shelter.shelter_id)
  const first = needs[0]
  const critical = shelter.severity === 'CRITICAL'
  const stale = isStale(shelter, now)

  const edit = (key: string, need: Need, change: Change, say: (surplus: number) => string, undoable = false) =>
    run(key, async () => {
      setUndo(null)
      const { surplus_qty } = await editNeed(sid, actor, need, change, refresh)
      if (undoable) setUndo({ need, text: `Ask for ${amount(need.requested_qty, need.sku)} again` })
      return say(surplus_qty)
    })

  const setSeverity = (severity: Severity) =>
    first &&
    edit('critical', first, (n) => ({ ...unchanged(n), severity }), () =>
      severity === 'CRITICAL'
        ? 'Marked as critical. You’re at the top of every volunteer’s list.'
        : 'No longer marked as critical.',
    )

  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
      <div className="grid gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="mr-1 text-2xl font-semibold">{shelter.name}</h2>
            {critical && <Tag lamp>Critical</Tag>}
            {stale && <StaleTag />}
          </div>
          <p className="text-mist">Numbers last checked {ago(now - Date.parse(shelter.need_updated_at))}</p>
        </div>

        {outcome && (
          <Notice problem={outcome.problem}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{outcome.text}</span>
              {undo && !outcome.problem && (
                <Button
                  look="quiet"
                  disabled={busy !== null}
                  onClick={() =>
                    edit('undo', findNeed(board, shelter.shelter_id, undo.need.sku) ?? undo.need, needExactly(undo.need.requested_qty), () =>
                      `Done. You’re asking for ${amount(undo.need.requested_qty, undo.need.sku)} again.`,
                    )
                  }
                >
                  {undo.text}
                </Button>
              )}
            </div>
          </Notice>
        )}

        {stale && first && (
          <article className="rounded-box border-2 border-lamp bg-dusk p-4 sm:p-5">
            <h3 className="text-xl font-semibold">Are these numbers still right?</h3>
            <p className="mt-1 mb-4 text-mist">Volunteers see a warning on your shelter until someone checks.</p>
            <Button
              look="needsYou"
              className="w-full sm:w-auto"
              busy={busy === 'confirm'}
              disabled={busy !== null}
              onClick={() => edit('confirm', first, unchanged, () => 'Thank you. The warning is gone.')}
            >
              Yes, still right
            </Button>
          </article>
        )}

        {needs.length === 0 && (
          <div className="rounded-box bg-dusk p-4 sm:p-5">
            <Empty>This shelter hasn’t asked for anything yet.</Empty>
          </div>
        )}
        {needs.map((need) => (
          <NeedPanel key={need.sku} need={need} busy={busy} edit={edit} />
        ))}
      </div>

      <div className="grid gap-4">
        <Incoming board={board} shelterId={shelter.shelter_id} now={now} />
        {first && (
          <Panel title={critical ? 'You’re marked as critical' : 'Is it urgent?'}>
            <p className="mb-4 text-mist">
              {critical
                ? 'Volunteers see you first, and spare blankets are sent your way first.'
                : 'Mark the shelter as critical if people would go cold tonight without help.'}
            </p>
            <Button
              look={critical ? 'quiet' : 'main'}
              className="w-full"
              busy={busy === 'critical'}
              disabled={busy !== null}
              onClick={() => setSeverity(critical ? 'NORMAL' : 'CRITICAL')}
            >
              {critical ? 'No longer critical' : 'Critical'}
            </Button>
          </Panel>
        )}
      </div>
    </div>
  )
}

interface NeedPanelProps {
  need: Need
  busy: string | null
  edit: (key: string, need: Need, change: Change, say: (surplus: number) => string, undoable?: boolean) => void
}

function NeedPanel({ need, busy, edit }: NeedPanelProps) {
  const [typing, setTyping] = useState(false)
  const items = itemWord(need.sku, 2)
  const met = need.requested_qty <= need.delivered_qty
  const key = (action: string) => `${action}-${need.sku}`

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const qty = Number(new FormData(event.currentTarget).get('qty'))
    setTyping(false)
    edit(key('exact'), need, needExactly(qty), () => `You’re now asking for ${amount(qty, need.sku)}.`)
  }

  return (
    <article className="rounded-box bg-dusk p-4 sm:p-5">
      <h3 className="text-xl font-semibold first-letter:uppercase">{items}</h3>
      <Progress need={need} />
      <div className="grid grid-cols-2 gap-2">
        <Button
          busy={busy === key('met')}
          disabled={busy !== null || met}
          onClick={() =>
            edit(
              key('met'),
              need,
              needMet,
              (surplus) =>
                surplus > 0
                  ? `Thank you. We’re asking if the ${amount(surplus, need.sku)} on the way can go where they’re needed.`
                  : `Thank you. Nobody will bring you more ${items}.`,
              true,
            )
          }
        >
          Need met
        </Button>
        <Button
          look="quiet"
          busy={busy === key('more')}
          disabled={busy !== null}
          onClick={() => edit(key('more'), need, needMore(MORE), () => `Done. You’ve asked for ${MORE} more ${items}.`)}
        >
          Need {MORE} more
        </Button>
      </div>
      {typing ? (
        <form onSubmit={submit} className="mt-3 flex flex-wrap items-end gap-2">
          <label className="grid gap-1 text-mist">
            Total {items} needed tonight
            <input
              name="qty"
              type="number"
              inputMode="numeric"
              min={0}
              max={MOST_REQUESTED}
              step={1}
              required
              autoFocus
              defaultValue={need.requested_qty}
              className="min-h-12 w-32 rounded-[10px] border border-line bg-night px-3 text-lg font-semibold text-paper"
            />
          </label>
          <Button type="submit" disabled={busy !== null}>
            Save
          </Button>
          <Button look="quiet" onClick={() => setTyping(false)}>
            Cancel
          </Button>
        </form>
      ) : (
        <button
          type="button"
          disabled={busy !== null}
          onClick={() => setTyping(true)}
          className="mt-2 min-h-11 text-mist underline decoration-line underline-offset-4 hover:text-paper"
        >
          Set an exact number
        </button>
      )}
    </article>
  )
}

/** Delivered, then on the way, then what nobody has taken yet. */
function Progress({ need }: { need: Need }) {
  const whole = Math.max(need.requested_qty, need.delivered_qty + need.pledged_qty, 1)
  const width = (qty: number) => ({ width: `${(100 * qty) / whole}%` })
  return (
    <>
      <p className="mt-1">
        {need.open_qty > 0 ? (
          <>
            <span className="text-2xl font-bold tabular-nums">{need.open_qty}</span> still needed
            <span className="text-mist"> of {need.requested_qty} asked for</span>
          </>
        ) : need.open_qty < 0 ? (
          <>
            <span className="text-2xl font-bold tabular-nums">{-need.open_qty}</span> more on the way than you need
          </>
        ) : need.requested_qty > 0 ? (
          'Everything you asked for is here or on the way.'
        ) : (
          <span className="text-mist">You’re not asking for any right now.</span>
        )}
      </p>
      <div className="mt-3 flex h-2.5 overflow-hidden rounded-full bg-rise" aria-hidden="true">
        <div className="bg-paper transition-[width]" style={width(need.delivered_qty)} />
        <div className="bg-mist/60 transition-[width]" style={width(need.pledged_qty)} />
      </div>
      <p className="mt-2 mb-4 flex flex-wrap gap-x-4 text-mist">
        <span>
          <i className="mr-1.5 inline-block size-2.5 rounded-full bg-paper" />
          {need.delivered_qty} delivered
        </span>
        <span>
          <i className="mr-1.5 inline-block size-2.5 rounded-full bg-mist/60" />
          {need.pledged_qty} on the way
        </span>
      </p>
    </>
  )
}

function Incoming({ board, shelterId, now }: { board: Board; shelterId: string; now: number }) {
  const incoming = claimsFor(board, shelterId)
  return (
    <Panel title="On the way to you">
      {incoming.length === 0 && <Empty>Nobody is bringing anything right now. You’ll see them here once they are.</Empty>}
      <ul className="grid gap-3">
        {incoming.map((claim) => (
          <li key={claim.claim_id} className="border-t border-rise pt-3 first:border-0 first:pt-0">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">
                {volunteerName(board, claim.volunteer_id)}, {amount(claim.qty, claim.sku)}
              </span>
              {claim.status === 'OVERDUE' && <Tag>Late</Tag>}
              {claim.status === 'EXPIRED' && <Tag>Expired</Tag>}
              {claim.simulated && <SimulatedTag />}
            </div>
            <p className="text-mist">{progressOf(board, claim, now)}</p>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function progressOf(board: Board, claim: Claim, now: number): string {
  const reroute = openReroute(board, claim, now)
  if (reroute) return `Asked to go to ${shelterName(board, reroute.to_shelter)} instead`
  if (claim.status === 'EXPIRED') return 'Never picked up. You’re asking for them again.'
  if (claim.status === 'CLAIMED') return 'Hasn’t picked them up yet'
  return claim.rerouted_from ? `Coming from ${shelterName(board, claim.rerouted_from)}` : 'Picked up and on the way'
}
