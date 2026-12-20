import { useState } from 'react'
import { Conservation } from '../components/Conservation'
import { Scoreboard } from '../components/Scoreboard'
import { TrialResult } from '../components/TrialResult'
import { Button, Notice, Panel, PoweredBy, SimulatedTag } from '../components/ui'
import { answerForAnother, canSendTwice, claimTooMany, questionToSteal, sendTwice, type Bench, type Trial } from '../lib/breakit'
import { editNeed, findNeed, vanArrived } from '../lib/needs'
import { useSession } from '../lib/session'
import { useAction } from '../lib/useAction'
import { shelterName, volunteerName } from '../lib/words'

/** The shelter that Maya is on the way to when a board starts. */
const VAN_SHELTER = 'a'

/** Try to break the ledger. Every answer on this page comes from the server. */
export function Safety() {
  const { board } = useSession()
  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
      <div className="grid gap-4 md:order-2">
        <Panel title="So far on this board">
          <Scoreboard board={board} />
        </Panel>
        <Conservation board={board} />
      </div>
      <div className="grid gap-4">
        <Attempt
          name="too-many"
          title="Take more than there is"
          about="Claim 999 blankets. The hub has far fewer, so nothing may move."
          button="Claim 999 blankets"
          attempt={claimTooMany}
          guard="Guarded by a condition in the DynamoDB transaction"
        />
        <Steal />
        <Attempt
          name="twice"
          title="Send the same claim twice"
          about="One blanket, sent twice with the same key, as a phone with bad signal would. It must count once. After a minute the blanket goes back."
          button={canSendTwice(board) ? 'Send it twice' : 'Nothing left to claim'}
          disabled={!canSendTwice(board)}
          attempt={sendTwice}
          guard="Guarded by Lambda Powertools Idempotency"
        />
      </div>
    </div>
  )
}

function Steal() {
  const { sid, board, actor, refresh } = useSession()
  const { busy, outcome, run } = useAction()
  const question = questionToSteal(board)
  if (question) {
    const owner = volunteerName(board, question.volunteer_id)
    return (
      <Attempt
        name="steal"
        title="Answer for someone else"
        about={`${owner} was asked to take blankets somewhere else. Say yes in ${owner}’s place, as another volunteer.`}
        button={`Say yes for ${owner}`}
        attempt={answerForAnother}
        guard="Guarded by an owner check in the API"
      />
    )
  }
  const need = findNeed(board, VAN_SHELTER, 'BLANKET_WOOL')
  const canAsk = need !== undefined && need.pledged_qty > 0 && need.requested_qty > need.delivered_qty
  return (
    <Panel title="Answer for someone else" aside={<SimulatedTag />}>
      <p className="mb-4 text-mist">
        Nobody has been asked anything yet.{' '}
        {canAsk
          ? `Send a van to ${shelterName(board, VAN_SHELTER)} first. Then whoever is on the way there gets a question you can try to steal.`
          : 'Reset the board on the Controls tab, then come back.'}
      </p>
      {outcome && <Notice problem={outcome.problem}>{outcome.text}</Notice>}
      {canAsk && (
        <Button
          look="quiet"
          className="mt-2 w-full sm:w-auto"
          busy={busy === 'ask'}
          disabled={busy !== null}
          onClick={() =>
            run('ask', async () => {
              await editNeed(sid, actor, need, vanArrived, refresh)
              return 'The van is there. The question takes a few seconds.'
            })
          }
        >
          Send the van
        </Button>
      )}
    </Panel>
  )
}

interface AttemptProps {
  name: string
  title: string
  about: string
  button: string
  disabled?: boolean
  attempt: (bench: Bench) => Promise<Trial>
  guard: string
}

function Attempt({ name, title, about, button, disabled = false, attempt, guard }: AttemptProps) {
  const { sid, refresh } = useSession()
  const { busy, outcome, run } = useAction()
  const [trial, setTrial] = useState<Trial | null>(null)
  return (
    <Panel title={title} aside={<SimulatedTag />}>
      <p className="mb-4 text-mist">{about}</p>
      <Button
        className="w-full sm:w-auto"
        busy={busy === name}
        disabled={disabled || busy !== null}
        onClick={() =>
          run(name, async () => {
            setTrial(null)
            setTrial(await attempt({ sid, look: refresh }))
          })
        }
      >
        {button}
      </Button>
      <div aria-live="polite">
        {outcome?.problem && (
          <div className="mt-4">
            <Notice problem>{outcome.text}</Notice>
          </div>
        )}
        {trial && <TrialResult trial={trial} />}
      </div>
      <PoweredBy>{guard}</PoweredBy>
    </Panel>
  )
}
