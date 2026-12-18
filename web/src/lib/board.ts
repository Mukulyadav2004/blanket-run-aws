import type { Board, Claim, Need, Reroute, Shelter, Stock } from './types'

const STALE_MS = 4 * 3_600_000
export const IN_FLIGHT = ['CLAIMED', 'PICKED_UP', 'OVERDUE']

export const isStale = (shelter: Shelter, now: number) => now - Date.parse(shelter.need_updated_at) > STALE_MS

export const isOpen = (reroute: Reroute, now: number) =>
  reroute.status === 'PROPOSED' && Date.parse(reroute.expires_at) > now

export const openReroute = (board: Board, claim: Claim, now: number) =>
  board.reroutes.find((r) => r.claim_id === claim.claim_id && isOpen(r, now))

const isStorm = (id: string) => id.startsWith('storm-')

/** The hub with the most of this item. Storm hubs belong to the storm only. */
export function bestStock(board: Board, sku: string): Stock | undefined {
  return board.stock
    .filter((s) => s.sku === sku && !isStorm(s.hub_id) && s.available_qty > 0)
    .sort((a, b) => b.available_qty - a.available_qty)[0]
}

/** Shelters that still need something: critical first, then the largest need. */
export function openNeeds(board: Board): { shelter: Shelter; need: Need }[] {
  return board.needs
    .filter((need) => need.open_qty > 0)
    .flatMap((need) => {
      const shelter = board.shelters.find((s) => s.shelter_id === need.shelter_id)
      return shelter ? [{ shelter, need }] : []
    })
    .sort(
      (a, b) =>
        Number(b.shelter.severity === 'CRITICAL') - Number(a.shelter.severity === 'CRITICAL') ||
        b.need.open_qty - a.need.open_qty,
    )
}
