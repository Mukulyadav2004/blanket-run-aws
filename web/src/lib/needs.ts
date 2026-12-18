import { ApiError, api, type NeedEdit } from './api'
import type { Board, Need } from './types'

export const MOST_REQUESTED = 10_000

/** What a desk wants, worked out from the numbers as they are now. */
export type Change = (need: Need) => Omit<NeedEdit, 'expected_version'>

/** "We have enough." Anything still on the way becomes surplus, and volunteers are asked to take it elsewhere. */
export const needMet: Change = (need) => ({ requested_qty: need.delivered_qty })
/** The judge console's version of "Need met": help came from outside. */
export const vanArrived: Change = (need) => ({ ...needMet(need), cause: 'municipal_van' })
export const needMore =
  (extra: number): Change =>
  (need) => ({ requested_qty: Math.min(MOST_REQUESTED, need.requested_qty + extra) })
export const needExactly =
  (qty: number): Change =>
  () => ({ requested_qty: qty })
export const unchanged: Change = (need) => ({ requested_qty: need.requested_qty })

export const findNeed = (board: Board, shelterId: string, sku: string) =>
  board.needs.find((n) => n.shelter_id === shelterId && n.sku === sku)

/**
 * Change a need. If someone else changed it first, look at the fresh numbers, work the change out again, and
 * try once more. The desk never hears about versions.
 */
export async function editNeed(
  sid: string,
  actor: string,
  need: Need,
  change: Change,
  refresh: () => Promise<Board>,
  put: typeof api.setNeed = api.setNeed,
) {
  const attempt = (now: Need) =>
    put(sid, actor, now.shelter_id, now.sku, { ...change(now), expected_version: now.version })
  try {
    return await attempt(need)
  } catch (error) {
    if (!(error instanceof ApiError) || error.code !== 'STALE_VERSION') throw error
    const fresh = findNeed(await refresh(), need.shelter_id, need.sku)
    if (!fresh) throw error
    return attempt(fresh)
  }
}
