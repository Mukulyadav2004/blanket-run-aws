import type { Board, Claim, Need, Reroute, Severity, StormReport } from './types'
import { uuid } from './uuid'

export const API_URL = (import.meta.env?.VITE_API_URL ?? 'http://localhost:8787').replace(/\/$/, '')

/** Response times mean something only when the API runs on AWS. */
export const runsOnAws = (url: string) => new URL(url, 'http://localhost').hostname.endsWith('.amazonaws.com')

const CLAIM_TRIES = 4

export class ApiError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly live: Record<string, number | string | null> = {},
    readonly retryAfterMs = 250,
  ) {
    super(message)
  }
}

/** What to tell a person about any failure. Never a stack trace. */
export function plainMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Please try again.'
}

interface Options {
  actor: string
  body?: unknown
  idempotencyKey?: string
}

async function request<T>(method: string, path: string, { actor, body, idempotencyKey }: Options): Promise<T> {
  const headers: Record<string, string> = { 'X-Actor': actor }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey

  let response: Response
  try {
    response = await fetch(API_URL + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) })
  } catch {
    throw new ApiError('OFFLINE', 'Blanket Run can’t be reached right now. Check your connection and try again.')
  }
  const answer = await response.json().catch(() => null)
  if (response.ok && answer) return answer as T
  if (response.status === 429) throw new ApiError('BUSY', 'Too many people at once. Try again in a moment.', {}, 1200)
  throw new ApiError(
    answer?.code ?? 'UNKNOWN',
    answer?.code && answer.code !== 'INTERNAL' ? answer.message : 'Something went wrong on our side. Please try again.',
    answer?.live ?? {},
    answer?.retry_after_ms,
  )
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Try again when the same request may well succeed the next time. */
async function persist<T>(attempt: () => Promise<T>, codes: string[], tries: number): Promise<T> {
  for (let left = tries - 1; ; left--) {
    try {
      return await attempt()
    } catch (error) {
      if (!(error instanceof ApiError) || !codes.includes(error.code) || left <= 0) throw error
      await pause(error.retryAfterMs)
    }
  }
}

export interface NewClaim {
  hub_id: string
  shelter_id: string
  sku: string
  qty: number
  /** Made by the judge console, so it is tagged everywhere. */
  simulated?: boolean
}

export interface NeedEdit {
  requested_qty: number
  expected_version?: number
  severity?: Severity
  /** Set when the judge console simulates the edit. */
  cause?: 'municipal_van'
}

export const api = {
  createSession: () =>
    persist(() => request<{ sid: string }>('POST', '/sessions', { actor: 'judge', body: {} }), ['BUSY'], 5),

  board: (sid: string, actor: string) =>
    request<Board>('GET', `/sessions/${encodeURIComponent(sid)}/board`, { actor }),

  /** One call per tap. Every retry carries the same key, so a tap can never claim twice. */
  claim(sid: string, actor: string, claim: NewClaim) {
    const idempotencyKey = uuid()
    return persist(
      () => request<{ claim: Claim }>('POST', `/sessions/${sid}/claims`, { actor, body: claim, idempotencyKey }),
      ['CONTENTION', 'IN_PROGRESS', 'OFFLINE', 'BUSY'],
      CLAIM_TRIES,
    )
  },

  pickup: (sid: string, actor: string, claimId: string) =>
    request<{ claim: Claim }>('POST', `/sessions/${sid}/claims/${claimId}/pickup`, { actor }),

  deliver: (sid: string, actor: string, claimId: string) =>
    request<{ claim: Claim }>('POST', `/sessions/${sid}/claims/${claimId}/deliver`, { actor }),

  accept: (sid: string, actor: string, rerouteId: string) =>
    request<{ claim: Claim; proposal: Reroute }>('POST', `/sessions/${sid}/reroutes/${rerouteId}/accept`, { actor }),

  decline: (sid: string, actor: string, rerouteId: string) =>
    request<{ proposal: Reroute }>('POST', `/sessions/${sid}/reroutes/${rerouteId}/decline`, { actor }),

  setNeed: (sid: string, actor: string, shelterId: string, sku: string, edit: NeedEdit) =>
    request<{ need: Need; surplus_qty: number }>('PUT', `/sessions/${sid}/shelters/${shelterId}/needs/${sku}`, {
      actor,
      body: edit,
    }),

  storm: (sid: string) =>
    persist(
      () => request<StormReport>('POST', `/sessions/${sid}/demo/storm`, { actor: 'judge', body: {} }),
      ['BUSY'],
      3,
    ),

  reset: (sid: string) =>
    persist(() => request<{ sid: string }>('POST', `/sessions/${sid}/demo/reset`, { actor: 'judge' }), ['BUSY'], 3),

  setAi: (sid: string, enabled: boolean) =>
    request<{ ai_enabled: boolean }>('PUT', `/sessions/${sid}/demo/ai`, { actor: 'judge', body: { enabled } }),

  setColdWave: (sid: string, enabled: boolean) =>
    request<{ cold_wave: boolean }>('PUT', `/sessions/${sid}/demo/cold-wave`, { actor: 'judge', body: { enabled } }),
}
