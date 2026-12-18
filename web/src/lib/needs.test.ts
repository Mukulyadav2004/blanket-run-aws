import { describe, expect, it, vi } from 'vitest'
import { ApiError, type NeedEdit } from './api'
import { editNeed, needMet, needMore } from './needs'
import type { Board, Need } from './types'

const need = (over: Partial<Need> = {}): Need => ({
  shelter_id: 'a',
  sku: 'BLANKET_WOOL',
  requested_qty: 20,
  pledged_qty: 15,
  delivered_qty: 0,
  open_qty: 5,
  version: 1,
  ...over,
})
const board = (n: Need) => ({ needs: [n] }) as unknown as Board
const stale = new ApiError('STALE_VERSION', 'Someone else changed this.')

/** A server that answers each call with the next item: an error to throw, or anything else to accept. */
function server(...answers: unknown[]) {
  const edits: NeedEdit[] = []
  const put = vi.fn(async (_sid: string, _actor: string, _shelter: string, _sku: string, edit: NeedEdit) => {
    edits.push(edit)
    const answer = answers.shift()
    if (answer) throw answer
    return { need: need(), surplus_qty: 0 }
  })
  return { put, edits }
}

describe('editNeed', () => {
  it('sends the version it saw, and does not refresh when that works', async () => {
    const { put, edits } = server()
    const refresh = vi.fn()
    await editNeed('s', 'desk:a', need(), needMore(5), refresh, put)
    expect(edits).toEqual([{ requested_qty: 25, expected_version: 1 }])
    expect(refresh).not.toHaveBeenCalled()
  })

  it('works the change out again from fresh numbers after STALE_VERSION', async () => {
    const { put, edits } = server(stale)
    const fresh = need({ requested_qty: 40, delivered_qty: 10, version: 4 })
    await editNeed('s', 'desk:a', need(), needMore(5), async () => board(fresh), put)
    expect(edits[1]).toEqual({ requested_qty: 45, expected_version: 4 })

    const met = server(stale)
    await editNeed('s', 'desk:a', need(), needMet, async () => board(fresh), met.put)
    expect(met.edits[1]).toEqual({ requested_qty: 10, expected_version: 4 })
  })

  it('retries only once', async () => {
    const { put } = server(stale, stale)
    await expect(editNeed('s', 'desk:a', need(), needMet, async () => board(need()), put)).rejects.toBe(stale)
    expect(put).toHaveBeenCalledTimes(2)
  })

  it('does not retry any other failure', async () => {
    const offline = new ApiError('OFFLINE', 'No connection.')
    const { put } = server(offline)
    await expect(editNeed('s', 'desk:a', need(), needMet, vi.fn(), put)).rejects.toBe(offline)
    expect(put).toHaveBeenCalledTimes(1)
  })
})
