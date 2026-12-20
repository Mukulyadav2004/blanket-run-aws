import { API_URL, api, runsOnAws } from '../lib/api'
import { stormKey } from '../lib/board'
import { useSession } from '../lib/session'
import type { StormReport } from '../lib/types'
import { useAction } from '../lib/useAction'
import { Button, Empty, Notice, Panel, PoweredBy, SimulatedTag } from './ui'

/** Six checks of the storm itself. The ledger's own invariants are shown as one more. */
const STORM_CHECKS = 6

export function StormPanel() {
  const { sid, board } = useSession()
  const { busy, outcome, run } = useAction()
  const report = board.storm
  return (
    <Panel title="Everyone at once" aside={<SimulatedTag />}>
      <p className="mb-4 text-mist">
        Stress test: 45 claims hit 10 blankets at once. Five are sent twice. Nobody gets a blanket that isn’t there.
      </p>
      <Button
        className="w-full sm:w-auto"
        busy={busy === 'storm'}
        disabled={busy !== null}
        onClick={() =>
          run('storm', async () => {
            await api.storm(sid, { idempotencyKey: stormKey(board) })
          })
        }
      >
        {report ? 'Run the storm again' : 'Run the storm'}
      </Button>
      <div className="mt-4" aria-live="polite">
        {outcome?.problem && <Notice problem>{outcome.text}</Notice>}
        {report ? <Report report={report} /> : !outcome && <Empty>The result and its seven checks show up here.</Empty>}
      </div>
      <PoweredBy>Guarded by DynamoDB transactions</PoweredBy>
    </Panel>
  )
}

function Report({ report }: { report: StormReport }) {
  const checks = report.invariants.slice(0, STORM_CHECKS)
  const ledger = report.invariants.slice(STORM_CHECKS)
  const others = Object.values(report.other).reduce((sum, n) => sum + n, 0)
  return (
    <>
      <dl className="mb-4 grid grid-cols-3 gap-3">
        <Figure value={report.committed} label="got a blanket" />
        <Figure value={report.out_of_stock} label="told there’s none left" />
        <Figure value={report.replays_ok} label="double taps caught" />
      </dl>
      {others > 0 && <p className="mb-3">{others} got no clear answer and would have to try again.</p>}
      <ul className="grid gap-1.5">
        {checks.map((check) => (
          <Check key={check.name} ok={check.ok} detail={check.detail}>
            {check.name}
          </Check>
        ))}
        {ledger.length > 0 && (
          <Check ok={ledger.every((c) => c.ok)} detail={ledger.filter((c) => !c.ok).map((c) => c.detail).join('; ')}>
            Stock, needs and claims still add up across the whole storm
          </Check>
        )}
      </ul>
      {runsOnAws(API_URL) && (
        <p className="mt-3 text-mist">
          Half had their answer within {report.p50_ms} ms, 95 in 100 within {report.p95_ms} ms.
        </p>
      )}
    </>
  )
}

function Figure({ value, label }: { value: number; label: string }) {
  return (
    <div className="flex flex-col-reverse justify-end">
      <dt className="text-sm leading-tight text-mist">{label}</dt>
      <dd className="text-3xl font-bold tabular-nums">{value}</dd>
    </div>
  )
}

function Check({ ok, detail, children }: { ok: boolean; detail: string; children: string }) {
  return (
    <li className="flex gap-2.5">
      <span aria-hidden="true" className={`font-bold ${ok ? 'text-paper' : 'text-lamp'}`}>
        {ok ? '✓' : '✗'}
      </span>
      <span>
        <span className="sr-only">{ok ? 'Passed: ' : 'Failed: '}</span>
        {children}
        {(!ok || detail.includes(' of ')) && detail && <span className="text-mist"> ({detail})</span>}
      </span>
    </li>
  )
}
