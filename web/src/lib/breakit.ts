import { ask as realAsk, type Reply } from './api'
import { isStorm, noShowClaim } from './board'
import type { Board, Reroute } from './types'
import { uuid } from './uuid'
import { amount, hubName, shelterName, volunteerName } from './words'

/** One request of an attempt, and what the server really answered. */
export interface Call {
  request: string
  reply: Reply
}

export interface Trial {
  /** The server did what it should, judged by its answers and by the board before and after. */
  held: boolean
  verdict: string
  calls: Call[]
}

export interface Bench {
  sid: string
  look: () => Promise<Board>
  ask?: typeof realAsk
}

const TOO_MANY = 999
const ACTOR = 'vol:kabir'

/** The same content, whatever the order of its fields. A stored answer can come back in another order. */
function sameContent(a: unknown, b: unknown): boolean {
  if (typeof a !== 'object' || typeof b !== 'object' || a === null || b === null) return a === b
  const [left, right] = [a, b] as Record<string, unknown>[]
  const names = Object.keys(left!)
  return names.length === Object.keys(right!).length && names.every((name) => name in right! && sameContent(left![name], right![name]))
}

const isRefusal = ({ status, body }: Reply, expected: number, code: string) =>
  status === expected && (body as { code?: string } | null)?.code === code

const available = (board: Board, hubId: string, sku: string) =>
  board.stock.find((s) => s.hub_id === hubId && s.sku === sku)?.available_qty

/** Ask for far more than there is. The condition inside the DynamoDB transaction has to refuse it. */
export async function claimTooMany({ sid, look, ask = realAsk }: Bench): Promise<Trial> {
  const before = await look()
  const stock = before.stock.find((s) => !isStorm(s.hub_id))!
  const need = before.needs.find((n) => n.sku === stock.sku && !isStorm(n.shelter_id))!
  const { hub_id, sku } = stock
  const body = { hub_id, shelter_id: need.shelter_id, sku, qty: TOO_MANY, simulated: true }
  const reply = await ask('POST', `/sessions/${sid}/claims`, { actor: ACTOR, body, idempotencyKey: uuid() })
  const [was, is] = [stock.available_qty, available(await look(), hub_id, sku)]
  const refused = isRefusal(reply, 409, 'OUT_OF_STOCK')
  const at = hubName(before, hub_id)
  return {
    held: refused && was === is,
    verdict: !refused
      ? 'This was not refused the way it should be.'
      : was === is
        ? `Refused. ${at} had ${amount(was, sku)} free before, and has ${is} now.`
        : `Refused, but the free stock went from ${was} to ${is} meanwhile. Something else is happening on this board, so try again.`,
    calls: [{ request: `POST /claims, ${amount(TOO_MANY, sku)}, as ${volunteerName(before, ACTOR)}`, reply }],
  }
}

/** The question to steal. An answered one works too: the server checks who is asking first. */
export const questionToSteal = (board: Board): Reroute | undefined =>
  [...board.reroutes].sort((a, b) => b.created_at.localeCompare(a.created_at))[0]

/** Say yes to a question that was put to somebody else. */
export async function answerForAnother({ sid, look, ask = realAsk }: Bench): Promise<Trial> {
  const before = await look()
  const question = questionToSteal(before)
  if (!question) return { held: false, verdict: 'Nobody has been asked anything on this board yet.', calls: [] }
  const thief = before.volunteers.find((v) => v.id !== question.volunteer_id)!
  const reply = await ask('POST', `/sessions/${sid}/reroutes/${question.reroute_id}/accept`, { actor: thief.id })
  const state = (board: Board) => [
    board.reroutes.find((r) => r.reroute_id === question.reroute_id)?.status,
    board.claims.find((c) => c.claim_id === question.claim_id)?.shelter_id,
  ]
  const after = await look()
  const same = state(before).join() === state(after).join()
  const owner = volunteerName(before, question.volunteer_id)
  const goal = shelterName(after, state(after)[1] ?? '')
  const refused = isRefusal(reply, 403, 'NOT_YOUR_CLAIM')
  return {
    held: refused && same,
    verdict: !refused
      ? 'This was not refused the way it should be.'
      : same
        ? `Refused. Only ${owner} can answer, and ${owner}’s blankets are still for ${goal}.`
        : `Refused, but ${owner}’s trip changed meanwhile. Perhaps ${owner} answered just now, so try again.`,
    calls: [{ request: `POST /reroutes/${question.reroute_id}/accept, ${owner}’s question, as ${thief.name}`, reply }],
  }
}

/** One item can still be claimed on this board. */
export const canSendTwice = (board: Board) => noShowClaim(board) !== null

/** A phone that loses its signal sends the same claim again. It must count once. */
export async function sendTwice({ sid, look, ask = realAsk }: Bench): Promise<Trial> {
  const before = await look()
  const plan = noShowClaim(before)
  if (!plan) return { held: false, verdict: 'There is nothing left to claim on this board.', calls: [] }
  const body = { ...plan, qty: 1 }
  const idempotencyKey = uuid()
  const send = () => ask('POST', `/sessions/${sid}/claims`, { actor: ACTOR, body, idempotencyKey })
  const free = (board: Board) => available(board, body.hub_id, body.sku)
  const name = `POST /claims, ${amount(1, body.sku)}, key ${idempotencyKey.slice(0, 8)}…`

  const first = await send()
  if (first.status !== 201) {
    return { held: false, verdict: 'The first claim did not go through, so there is nothing to repeat.', calls: [{ request: name, reply: first }] }
  }
  const between = await look()
  const second = await send()
  const after = await look()
  const same = second.status === 201 && second.replayed && sameContent(first.body, second.body)
  const counts = [free(before), free(between), free(after)]
  const once = counts[1] === counts[0]! - 1 && counts[2] === counts[1]
  return {
    held: same && once,
    verdict: !same
      ? 'The second answer is not the same as the first.'
      : once
        ? `Same answer, same claim. Free stock: ${counts[0]} before, ${counts[1]} after the first, ${counts[2]} after the second.`
        : `Same answer, but the free stock went ${counts.join(' → ')}. Something else is happening on this board, so try again.`,
    calls: [
      { request: name, reply: first },
      { request: `${name} again`, reply: second },
    ],
  }
}
