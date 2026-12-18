import { useSession } from '../lib/session'
import type { Stock } from '../lib/types'
import { hubName, itemWord } from '../lib/words'
import { Empty, Panel, SimulatedTag } from './ui'

const PLACES: [keyof Stock, string][] = [
  ['available_qty', 'free'],
  ['reserved_qty', 'set aside'],
  ['in_transit_qty', 'on the road'],
  ['delivered_qty', 'delivered'],
]

/** Where every item is. The four numbers always add up to the total. */
export function HubStock() {
  const { board } = useSession()
  return (
    <Panel title="Where everything is">
      {board.stock.length === 0 && <Empty>No hub has any stock yet.</Empty>}
      <ul className="grid gap-4">
        {board.stock.map((stock) => (
          <li key={stock.hub_id + stock.sku}>
            <p className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">
                {stock.total_qty} {itemWord(stock.sku, stock.total_qty)} from {hubName(board, stock.hub_id)}
              </span>
              {board.hubs.find((h) => h.hub_id === stock.hub_id)?.simulated && <SimulatedTag />}
            </p>
            <dl className="mt-1 grid grid-cols-4 gap-2">
              {PLACES.map(([field, label]) => (
                <div key={field} className="flex flex-col-reverse justify-end">
                  <dt className="text-sm leading-tight text-mist">{label}</dt>
                  <dd className="text-xl font-bold tabular-nums">{stock[field]}</dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
    </Panel>
  )
}
