import type { NewClaim } from './api'
import type { Board, Claim, Need, Reroute, Shelter, Stock } from './types'

const STALE_MS = 4 * 3_600_000
const EARLIER_MS = 30 * 60_000
export const IN_FLIGHT = ['CLAIMED', 'PICKED_UP', 'OVERDUE']

const newestFirst = (a: Claim, b: Claim) => b.created_at.localeCompare(a.created_at)

/** What a volunteer sees of their claims. An expired claim stays, so nobody wonders where it went. */
export function claimsOf(board: Board, volunteer: string): Record<'active' | 'expired' | 'delivered', Claim[]> {
  const mine = board.claims.filter((c) => c.volunteer_id === volunteer)
  const withStatus = (...statuses: string[]) => mine.filter((c) => statuses.includes(c.status))
  return {
    active: withStatus(...IN_FLIGHT),
    expired: withStatus('EXPIRED').sort(newestFirst),
    delivered: withStatus('DELIVERED').sort(newestFirst),
  }
}

/** What is on the way to a shelter, then what was meant for it but never picked up. */
export function claimsFor(board: Board, shelterId: string): Claim[] {
  const theirs = board.claims.filter((c) => c.shelter_id === shelterId)
  return [
    ...theirs.filter((c) => IN_FLIGHT.includes(c.status)),
    ...theirs.filter((c) => c.status === 'EXPIRED').sort(newestFirst),
  ]
}

export const isStale = (shelter: Shelter, now: number) => now - Date.parse(shelter.need_updated_at) > STALE_MS

/** Nobody has touched this board for a while, as when someone opens an old link. */
export const isFromEarlier = (board: Board) =>
  Date.parse(board.server_time) - Date.parse(board.last_activity_at) > EARLIER_MS

export const isOpen = (reroute: Reroute, now: number) =>
  reroute.status === 'PROPOSED' && Date.parse(reroute.expires_at) > now

export const openReroute = (board: Board, claim: Claim, now: number) =>
  board.reroutes.find((r) => r.claim_id === claim.claim_id && isOpen(r, now))

/**
 * The key for the next storm on this board. The story and the judge console both use it, on every page: whoever
 * asks while that storm is running gets its result, not a second storm. After the report, the next storm has a new key.
 */
export const stormKey = (board: Board) => `storm-${board.round_id}-${board.storm?.run_id ?? 'first'}`

export const isStorm = (id: string) => id.startsWith('storm-')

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

/** One entry per shelter with everything it still needs: the highest score first, then those without one. */
export function sheltersInNeed(board: Board): { shelter: Shelter; needs: Need[] }[] {
  const entries: { shelter: Shelter; needs: Need[] }[] = []
  for (const { shelter, need } of openNeeds(board)) {
    const entry = entries.find((e) => e.shelter === shelter)
    if (entry) entry.needs.push(need)
    else entries.push({ shelter, needs: [need] })
  }
  const score = ({ shelter }: { shelter: Shelter }) => shelter.score ?? -1
  // Equal scores go by id, like on the server, so that the best pick is always on top.
  return entries.sort(
    (a, b) => score(b) - score(a) || (score(a) < 0 ? 0 : a.shelter.shelter_id.localeCompare(b.shelter.shelter_id)),
  )
}

export const NO_SHOW = 'vol:rohit'

/** A claim Rohit can abandon: for the shelter that needs the most, as long as a hub has some left. */
export function noShowClaim(board: Board): NewClaim | null {
  for (const { shelter, need } of openNeeds(board)) {
    const stock = bestStock(board, need.sku)
    if (!stock) continue
    const qty = Math.min(5, need.open_qty, stock.available_qty)
    return { hub_id: stock.hub_id, shelter_id: shelter.shelter_id, sku: need.sku, qty, simulated: true }
  }
  return null
}

/** The latest claim Rohit was made to abandon. */
export const latestNoShow = (board: Board): Claim | undefined =>
  board.claims
    .filter((c) => c.volunteer_id === NO_SHOW && c.simulated)
    .sort(newestFirst)[0]
