import { ApiError, plainMessage } from './api'
import { amount, itemWord } from './words'

/** Why a claim did not go through, with the numbers as they are now. */
export function claimRefused(error: unknown, shelter: string, sku: string): string {
  if (error instanceof ApiError && error.code === 'OUT_OF_STOCK') {
    const left = Number(error.live.available_qty ?? 0)
    return left > 0
      ? `Someone was faster. ${amount(left, sku)} left at the hub, so try a smaller number.`
      : `Someone was faster. The hub has no ${itemWord(sku, 2)} left right now.`
  }
  if (error instanceof ApiError && error.code === 'NEED_FILLED') {
    const open = Number(error.live.open_qty ?? 0)
    return open > 0 ? `${shelter} needs only ${open} more now.` : `${shelter} needs no more ${itemWord(sku, 2)} now.`
  }
  return plainMessage(error)
}
