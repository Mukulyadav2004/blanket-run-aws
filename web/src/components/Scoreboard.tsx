import type { Board } from '../lib/types'

/** The evening in one line. The server counts all three: from the ledger checks, and from the refusals it made. */
export function Scoreboard({ board }: { board: Board }) {
  if (!board.safety) return null // the API is older than this page
  const { double_claims, lost } = board.safety
  const figures: [number, string, boolean][] = [
    [double_claims, double_claims === 1 ? 'double claim' : 'double claims', double_claims === 0],
    [lost, lost === 1 ? 'blanket lost' : 'blankets lost', lost === 0],
    [board.tally.oversells_refused.total, 'refused cleanly', true],
  ]
  return (
    <p aria-label="Scoreboard" className="flex flex-wrap items-baseline gap-x-2">
      {figures.map(([count, label, good], index) => (
        <span key={label} className={`whitespace-nowrap ${good ? '' : 'text-bad'}`}>
          <b className="text-xl tabular-nums">{count}</b> {label}
          {index < figures.length - 1 && <span className="ml-2 text-mist">·</span>}
        </span>
      ))}
    </p>
  )
}
