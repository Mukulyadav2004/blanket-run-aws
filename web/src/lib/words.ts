import type { Board, Reroute } from './types'

const ITEMS: Record<string, [one: string, many: string]> = {
  BLANKET_WOOL: ['blanket', 'blankets'],
  JACKET_ADULT: ['jacket', 'jackets'],
  JACKET_CHILD: ['kids’ jacket', 'kids’ jackets'],
}

export function itemWord(sku: string, qty: number): string {
  const [one, many] = ITEMS[sku] ?? ['item', 'items']
  return qty === 1 ? one : many
}

export const amount = (qty: number, sku: string) => `${qty} ${itemWord(sku, qty)}`

export const shelterName = (board: Board, id: string) =>
  board.shelters.find((s) => s.shelter_id === id)?.name ?? 'the storm shelter'

export const hubName = (board: Board, id: string) =>
  (board.hubs.find((h) => h.hub_id === id)?.name ?? 'the hub').split(' — ')[0]!

export const volunteerName = (board: Board, id: string) =>
  board.volunteers.find((v) => v.id === id)?.name ?? 'A simulated volunteer'

/** Who worded a reroute question, for the pill on its card. */
export function writtenBy(source: Reroute['decision_source']): string {
  if (source === 'BEDROCK_NOVA') return 'Written by Nova AI'
  if (source === 'GROQ_LLAMA') return 'Written by AI (Llama on Groq)'
  return 'Standard message'
}
