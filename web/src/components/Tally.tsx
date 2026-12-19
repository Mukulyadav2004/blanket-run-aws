import { useSession } from '../lib/session'
import type { Tally as Counts } from '../lib/types'

const FIGURES: [keyof Counts, string][] = [
  ['delivered', 'items delivered'],
  ['oversells_refused', 'claims refused because the stock was gone'],
  ['returned', 'unclaimed items put back by the timer'],
  ['redirected', 'blankets redirected mid-way'],
]

/** Counted from what the ledger stored for this board. Simulated shares are always named. */
export function Tally() {
  const { board, earlier } = useSession()
  if (earlier) {
    return <p className="border-y border-rise py-4 text-mist">The totals of this earlier board are hidden until you choose above.</p>
  }
  return (
    <section aria-label="Tonight so far" className="border-y border-rise py-4">
      <dl className="grid grid-cols-2 gap-x-4 gap-y-5 md:grid-cols-4">
        {FIGURES.map(([name, label]) => {
          const { total, simulated } = board.tally[name]
          return (
            <div key={name} className="flex flex-col">
              <dt className="order-2 mt-1 leading-tight">{label}</dt>
              <dd className="order-1 text-4xl leading-none font-bold tabular-nums">{total}</dd>
              {simulated > 0 && (
                <dd className="order-3 mt-1 text-sm text-mist">{simulated === total ? 'all simulated' : `${simulated} simulated`}</dd>
              )}
            </div>
          )
        })}
      </dl>
    </section>
  )
}
