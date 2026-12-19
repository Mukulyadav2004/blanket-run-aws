import type { ReactNode } from 'react'
import { api } from '../lib/api'
import { isOpen, latestNoShow, NO_SHOW, noShowClaim } from '../lib/board'
import { editNeed, findNeed, vanArrived } from '../lib/needs'
import { useSession } from '../lib/session'
import { countdown, useClock } from '../lib/time'
import { useAction } from '../lib/useAction'
import { amount, hubName, shelterName, volunteerName } from '../lib/words'
import { Button, Notice, Panel, PoweredBy, SimulatedTag, Switch } from './ui'

/** The shelter the van drives to. In the scenario, Maya is on the way there. */
const VAN_SHELTER = 'a'

export function AbandonedPickup() {
  const { sid, board, clockOffset } = useSession()
  const now = useClock() + clockOffset
  const { busy, outcome, run } = useAction()
  const next = noShowClaim(board)
  const last = latestNoShow(board)
  const waiting = last?.status === 'CLAIMED'

  let status: ReactNode = null
  if (last && waiting) {
    const left = Date.parse(last.lease_expires_at!) - now
    status =
      left > 0 ? (
        <>
          <span className="text-2xl font-bold tabular-nums">{countdown(left)}</span> until Rohit’s{' '}
          {amount(last.qty, last.sku)} {last.qty === 1 ? 'goes' : 'go'} back to {hubName(board, last.hub_id)}
        </>
      ) : (
        'Time is up. Putting them back…'
      )
  } else if (last?.status === 'EXPIRED') {
    status = `Rohit never came. ${amount(last.qty, last.sku)} went back on the board by themselves.`
  }

  return (
    <Panel title="A pickup nobody makes" aside={<SimulatedTag />}>
      <p className="mb-4 text-mist">Rohit claims blankets and never comes for them. After a minute, others can have them.</p>
      {status && <p className="mb-4">{status}</p>}
      {outcome?.problem && <Notice problem>{outcome.text}</Notice>}
      <Button
        className="w-full"
        busy={busy === 'no-show'}
        disabled={busy !== null || waiting || !next}
        onClick={() =>
          run('no-show', async () => {
            await api.claim(sid, NO_SHOW, next!)
          })
        }
      >
        {waiting ? 'Waiting for Rohit' : next ? `Claim ${amount(next.qty, next.sku)} as Rohit` : 'Nothing left to claim'}
      </Button>
      <PoweredBy>Timer: AWS Step Functions</PoweredBy>
    </Panel>
  )
}

export function MunicipalVan() {
  const { sid, board, actor, setActor, refresh, clockOffset } = useSession()
  const now = useClock() + clockOffset
  const { busy, outcome, run } = useAction()
  const need = findNeed(board, VAN_SHELTER, 'BLANKET_WOOL')
  const where = shelterName(board, VAN_SHELTER)
  const proposal = board.reroutes.find((r) => r.from_shelter === VAN_SHELTER && isOpen(r, now))
  const enough = !need || need.requested_qty <= need.delivered_qty

  return (
    <Panel title="A van gets there first" aside={<SimulatedTag />}>
      <p className="mb-4 text-mist">
        A city van brings blankets to {where}. Whoever is still on the way there is asked to go where they’re needed.
      </p>
      {proposal ? (
        <div className="mb-4 grid gap-3">
          <p>
            {volunteerName(board, proposal.volunteer_id)} was asked to take {amount(proposal.qty, proposal.sku)} to{' '}
            {shelterName(board, proposal.to_shelter)}.
          </p>
          <Button look="needsYou" onClick={() => setActor(proposal.volunteer_id)}>
            Answer as {volunteerName(board, proposal.volunteer_id)}
          </Button>
        </div>
      ) : (
        enough && <p className="mb-4">{where} has enough now.</p>
      )}
      {outcome?.problem && <Notice problem>{outcome.text}</Notice>}
      {!enough && (
        <Button
          className="w-full"
          busy={busy === 'van'}
          disabled={busy !== null}
          onClick={() =>
            run('van', async () => {
              await editNeed(sid, actor, need, vanArrived, refresh)
            })
          }
        >
          Municipal van arrived at {where}
        </Button>
      )}
      <PoweredBy>DynamoDB Streams → reconciler</PoweredBy>
    </Panel>
  )
}

export function ColdNight() {
  const { sid, board } = useSession()
  const { busy, outcome, run } = useAction()
  const on = board.weather.simulated
  return (
    <Panel title="A cold-wave night" aside={<SimulatedTag />}>
      {outcome?.problem && (
        <div className="mb-4">
          <Notice problem>{outcome.text}</Notice>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-center">
        <div>
          <h3 className="font-semibold" id="cold-label">
            Simulate a cold-wave night
          </h3>
          <p className="text-mist">Turns Code Frost on for this board only. The temperature shown stays the real one.</p>
        </div>
        <Switch
          on={on}
          labelledBy="cold-label"
          busy={busy === 'cold-wave'}
          disabled={busy !== null}
          onClick={() =>
            run('cold-wave', async () => {
              await api.setColdWave(sid, !on)
            })
          }
        />
      </div>
    </Panel>
  )
}

export function Settings() {
  const { sid, board } = useSession()
  const { busy, outcome, run } = useAction()
  const on = board.ai_enabled
  return (
    <Panel title="This board">
      {outcome && (
        <div className="mb-4">
          <Notice problem={outcome.problem}>{outcome.text}</Notice>
        </div>
      )}
      <div className="grid gap-4 sm:grid-cols-[1fr_auto] sm:items-center">
        <div>
          <h3 className="font-semibold" id="ai-label">
            Let AI word the messages
          </h3>
          <p className="text-mist">
            Code always decides who goes where. With this off, or if the AI is slow or wrong, a standard message is used.
          </p>
          <p className="text-sm text-mist">Wording by Strands Agents (AWS open-source agent SDK)</p>
        </div>
        <Switch
          on={on}
          labelledBy="ai-label"
          busy={busy === 'ai'}
          disabled={busy !== null}
          onClick={() =>
            run('ai', async () => {
              await api.setAi(sid, !on)
            })
          }
        />
        <div>
          <h3 className="font-semibold">Start over</h3>
          <p className="text-mist">Puts every blanket, need and claim back to how the evening began.</p>
        </div>
        <Button
          look="quiet"
          className="justify-self-start"
          busy={busy === 'reset'}
          disabled={busy !== null}
          onClick={() =>
            run('reset', async () => {
              await api.reset(sid)
              return 'The board is back to the start of the evening.'
            })
          }
        >
          Reset the board
        </Button>
      </div>
    </Panel>
  )
}
