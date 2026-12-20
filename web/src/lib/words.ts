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

/** "Hub Alpha — Deccan collection point" is just "Hub Alpha" in a sentence. */
export const shortName = (hub: string) => hub.split(' — ')[0]!

export const hubName = (board: Board, id: string) =>
  shortName(board.hubs.find((h) => h.hub_id === id)?.name ?? 'the hub')

export const volunteerName = (board: Board, id: string) =>
  board.volunteers.find((v) => v.id === id)?.name ?? 'A simulated volunteer'

const ENGINES: Record<Reroute['decision_source'], string> = {
  GROQ: 'Groq via Strands Agents',
  BEDROCK_NOVA: 'Bedrock Nova',
  DETERMINISTIC_FALLBACK: 'Rule-based fallback',
}

/** Which engine worded a reroute question, for the pill on its card. Code alone decides who goes where. */
export const writtenBy = (source: Reroute['decision_source']) => ENGINES[source]
