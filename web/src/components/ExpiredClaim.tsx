import type { Board, Claim } from '../lib/types'
import { amount, hubName, shelterName } from '../lib/words'
import { SimulatedTag, Tag } from './ui'

/** A claim nobody picked up in time. It stays on the page, and says where the stock went. */
export function ExpiredClaim({ board, claim }: { board: Board; claim: Claim }) {
  return (
    <article className="rounded-box border border-line p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-xl font-semibold text-mist">
          {amount(claim.qty, claim.sku)} for {shelterName(board, claim.shelter_id)}
        </h3>
        <div className="flex flex-wrap gap-2">
          <Tag>Expired</Tag>
          {claim.simulated && <SimulatedTag />}
        </div>
      </div>
      <p className="mt-1 text-mist">
        The pickup time ran out. {claim.qty === 1 ? 'It is' : 'They are'} back at {hubName(board, claim.hub_id)} for others to take.
      </p>
    </article>
  )
}
