import { isStorm } from '../lib/board'
import type { Board } from '../lib/types'
import { itemWord } from '../lib/words'
import { Empty, Panel } from './ui'

const CHECKS = [
  'Every item is at a hub, with a volunteer, or delivered',
  'What each shelter still needs is right',
  'Each claim is set aside at its hub',
  'Each claim is counted at its shelter',
]

/** Nothing appears and nothing gets lost. The sums and the verdict both come from the server's ledger checks. */
export function Conservation({ board }: { board: Board }) {
  const { safety } = board
  if (!safety) {
    return (
      <Panel title="Is every blanket accounted for?">
        <Empty>This needs the latest version of the server.</Empty>
      </Panel>
    )
  }
  const ok = safety.checks.every((check) => check.ok)
  return (
    <Panel
      title="Is every blanket accounted for?"
      aside={
        <span className={`rounded-md border px-2 py-0.5 font-semibold ${ok ? 'border-good text-good' : 'border-bad text-bad'}`}>
          {ok ? '✓ Adds up' : '✗ Does not add up'}
        </span>
      }
    >
      <div className="grid gap-4">
        {safety.balance.map(({ sku, started, available, claimed, delivered }) => {
          const now = available + claimed + delivered
          return (
            <div key={sku}>
              <h3 className="font-semibold first-letter:uppercase">{itemWord(sku, 2)}</h3>
              <p className="tabular-nums">
                {available} available + {claimed} claimed + {delivered} delivered ={' '}
                <b className={`text-xl ${now === started ? 'text-good' : 'text-bad'}`}>{now}</b>
              </p>
              <p className="text-mist tabular-nums">Started with {started}</p>
            </div>
          )
        })}
      </div>
      {board.hubs.some((hub) => isStorm(hub.hub_id)) && (
        <p className="mt-2 text-sm text-mist">Includes the simulated blankets of every storm.</p>
      )}
      <ul className="mt-4 grid gap-1.5 border-t border-rise pt-4">
        {safety.checks.map((check) => (
          <li key={check.invariant} className="flex gap-2.5">
            <span aria-hidden="true" className={`font-bold ${check.ok ? 'text-good' : 'text-bad'}`}>
              {check.ok ? '✓' : '✗'}
            </span>
            <span className="min-w-0 break-words">
              <span className="sr-only">{check.ok ? 'Passed: ' : 'Failed: '}</span>
              {CHECKS[check.invariant - 1]}
              {!check.ok && <span className="text-mist"> ({check.detail})</span>}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
