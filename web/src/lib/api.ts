import type { Board, Claim, Need, Reroute, Severity, StormReport } from './types'
import { pause } from './flight'
import { uuid } from './uuid'

export const API_URL = (import.meta.env?.VITE_API_URL ?? 'http://localhost:8787').replace(/\/$/, '')

/** Response times mean something only when the API runs on AWS. */
export const runsOnAws = (url: string) => new URL(url, 'http://localhost').hostname.endsWith('.amazonaws.com')

const CLAIM_TRIES = 4
/** A storm takes a few seconds, and at most half a minute. */
const DEMO_TRIES = 40
const DEMO_PAUSE_MS = 1000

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

/** How to send a request that must count only once. */
export interface Once {
  /** The server does the work once per key, and answers a repeated request with the first result. */
  idempotencyKey?: string
  signal?: AbortSignal
}

interface Options extends Once {
  actor: string
  body?: unknown
}

async function send(method: string, path: string, { actor, body, idempotencyKey, signal }: Options): Promise<Response> {
  const headers: Record<string, string> = { 'X-Actor': actor }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey

  try {
    const payload = body === undefined ? undefined : JSON.stringify(body)
    return await fetch(API_URL + path, { method, headers, body: payload, signal })
  } catch {
    signal?.throwIfAborted()
    throw new ApiError('OFFLINE', 'Blanket Run can’t be reached right now. Check your connection and try again.')
  }
}

async function request<T>(method: string, path: string, options: Options): Promise<T> {
  const response = await send(method, path, options)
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

/** An answer exactly as the server gave it. */
export interface Reply {
  status: number
  body: unknown
  /** The server says that it did not do the work again. */
  replayed: boolean
}

/** Send a request once and return whatever comes back. A refusal is an answer too. */
export async function ask(method: string, path: string, options: Options): Promise<Reply> {
  const response = await send(method, path, options)
  const body: unknown = await response.json().catch(() => null)
  return { status: response.status, body, replayed: response.headers.get('X-Idempotent-Replay') === 'true' }
}

/**
 * Try again when the same request may well succeed the next time. Every try carries the same key, so the work is
 * never done twice. Nothing without a key may be repeated like this.
 */
async function persist<T>(
  attempt: (once: Once) => Promise<T>,
  { idempotencyKey = uuid(), signal }: Once,
  { codes, tries, pauseMs = 0 }: { codes: string[]; tries: number; pauseMs?: number },
): Promise<T> {
  for (let left = tries - 1; ; left--) {
    try {
      return await attempt({ idempotencyKey, signal })
    } catch (error) {
      if (!(error instanceof ApiError) || !codes.includes(error.code) || left <= 0) throw error
      await pause(Math.max(error.retryAfterMs, pauseMs), signal)
    }
  }
}

/** IN_PROGRESS: the same request is already running, perhaps sent by another page. Wait for its result. */
const DEMO_RETRIES = { codes: ['IN_PROGRESS', 'BUSY'], tries: DEMO_TRIES, pauseMs: DEMO_PAUSE_MS }

export interface NewClaim {
  hub_id: string
  shelter_id: string
  sku: string
  qty: number
  /** Made by the judge console, so it is tagged everywhere. */
  simulated?: boolean
  /** Made by the story, which gives it a shorter pickup time. */
  story?: boolean
}

export interface NeedEdit {
  requested_qty: number
  expected_version?: number
  severity?: Severity
  /** Set when the judge console simulates the edit. */
  cause?: 'municipal_van'
}

export const api = {
  createSession: () => request<{ sid: string }>('POST', '/sessions', { actor: 'judge', body: {} }),

  board: (sid: string, actor: string) =>
    request<Board>('GET', `/sessions/${encodeURIComponent(sid)}/board`, { actor }),

  /** One call per tap. */
  claim: (sid: string, actor: string, claim: NewClaim, once: Once = {}) =>
    persist(
      (same) => request<{ claim: Claim }>('POST', `/sessions/${sid}/claims`, { actor, body: claim, ...same }),
      once,
      { codes: ['CONTENTION', 'IN_PROGRESS', 'OFFLINE', 'BUSY'], tries: CLAIM_TRIES },
    ),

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

  storm: (sid: string, once: Once = {}) =>
    persist(
      (same) => request<StormReport>('POST', `/sessions/${sid}/demo/storm`, { actor: 'judge', body: {}, ...same }),
      once,
      DEMO_RETRIES,
    ),

  reset: (sid: string, once: Once = {}) =>
    persist(
      (same) => request<{ sid: string }>('POST', `/sessions/${sid}/demo/reset`, { actor: 'judge', ...same }),
      once,
      DEMO_RETRIES,
    ),

  setAi: (sid: string, enabled: boolean) =>
    request<{ ai_enabled: boolean }>('PUT', `/sessions/${sid}/demo/ai`, { actor: 'judge', body: { enabled } }),

  setColdWave: (sid: string, enabled: boolean) =>
    request<{ cold_wave: boolean }>('PUT', `/sessions/${sid}/demo/cold-wave`, { actor: 'judge', body: { enabled } }),
}
