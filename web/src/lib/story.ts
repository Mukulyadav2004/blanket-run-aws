import { ApiError, api as realApi } from './api'
import { latestNoShow, NO_SHOW, noShowClaim } from './board'
import { findNeed, vanArrived } from './needs'
import type { Board, Claim, Reroute } from './types'
import { amount, hubName, shelterName, volunteerName } from './words'

export const STEPS = 5
const VAN_SHELTER = 'a'
const JUDGE = 'judge'
/** Longer than any pickup time, so the story ends even if a timer is stuck. */
const LAST_TIMERS_S = 90

export interface Caption {
  step: number
  text: string
  /** Server time to count down to, in milliseconds. */
  until?: number
}

export interface Stage {
  sid: string
  /** Fetch the board, and show it. */
  look: () => Promise<Board>
  /** Switch the screen to this person. */
  show: (actor: string) => void
  say: (caption: Caption) => void
  /** Rejects when the viewer stops the story. */
  sleep: (ms: number) => Promise<void>
  /** Aborted when the viewer stops the story, so a request or a retry does not go on without it. */
  signal?: AbortSignal
  api?: Pick<typeof realApi, 'reset' | 'storm' | 'claim' | 'setNeed' | 'accept' | 'deliver'>
}

/** Nothing has happened on this board since it was made. */
export const isFresh = (board: Board) =>
  !board.storm &&
  board.reroutes.length === 0 &&
  board.claims.every((c) => c.status === 'PICKED_UP' && !c.lease_expires_at) &&
  board.needs.every((n) => n.version === 1)

const codeOf = (error: unknown) => (error instanceof ApiError ? error.code : null)

/**
 * Storm, abandoned pickup, van, reroute, delivery: all through the same calls that people's taps make.
 *
 * Two pages can play on the same board, because its address can be shared. So each step happens once per round of
 * the board, not once per page: its key is made from the round, and the other page gets the same result.
 */
export async function playStory({ sid, look: lookNow, show, say, sleep, signal, api = realApi }: Stage): Promise<void> {
  let round: string | null = null
  const once = (step: string) => ({ idempotencyKey: `story-${round}-${step}`, signal })

  async function look(): Promise<Board> {
    const seen = await lookNow()
    if (round !== null && seen.round_id !== round) {
      throw new ApiError('STARTED_OVER', 'Someone started this board over on another page.')
    }
    return seen
  }

  /** Look once a second until there is something to see. */
  async function waitFor<T>(find: (board: Board) => T | undefined, seconds: number, otherwise: string): Promise<T> {
    for (let left = seconds; left > 0; left--) {
      const found = await look().then(find, (error) => {
        if (codeOf(error) === 'STARTED_OVER') throw error
        return undefined // one missed look is no reason to stop
      })
      if (found !== undefined) return found
      await sleep(1000)
    }
    throw new ApiError('TIMEOUT', otherwise)
  }

  show(JUDGE)
  let board = await look()
  round = board.round_id
  if (!isFresh(board)) {
    say({ step: 1, text: 'First, this board goes back to the start of the evening.' })
    await api.reset(sid, once('reset'))
    round = null
    board = await look()
    round = board.round_id
    await sleep(2000)
  }

  say({ step: 1, text: 'A cold night. 45 volunteers reach for the same 10 blankets, all at once.' })
  await sleep(4000)
  const storm = await api.storm(sid, once('storm'))
  board = await look()
  say({
    step: 1,
    text: storm.passed
      ? `${storm.committed} got one, and ${storm.out_of_stock} were told right away that none are left. No blanket was promised twice.`
      : 'Something didn’t add up this time. The failed check is marked below.',
  })
  await sleep(8000)

  const leaseLeft = (c: Claim) => (Date.parse(c.lease_expires_at!) - Date.parse(c.created_at)) / 1000
  show(NO_SHOW)
  const claim = await abandoned()
  await look()
  const held = amount(claim.qty, claim.sku)
  say({
    step: 2,
    text: `Rohit claims ${held} and never comes. They’re held for ${leaseLeft(claim)} seconds. This is a real AWS Step Functions timer, not an animation.`,
    until: Date.parse(claim.lease_expires_at!),
  })
  await waitFor(
    (b) => b.claims.find((c) => c.claim_id === claim.claim_id && c.status === 'EXPIRED'),
    leaseLeft(claim) + 45,
    'Rohit’s blankets are taking longer than they should to come back.',
  )
  say({ step: 2, text: `Time’s up. ${held} are back at ${hubName(board, claim.hub_id)}, and nobody had to chase Rohit.` })
  await sleep(6000)

  board = await look()
  const need = findNeed(board, VAN_SHELTER, 'BLANKET_WOOL')
  if (!need) throw new ApiError('NO_NEED', 'The shelter in this story has no need to meet.')
  const full = shelterName(board, VAN_SHELTER)
  show(`desk:${VAN_SHELTER}`)
  say({ step: 3, text: `A city van brings blankets to ${full}. It has enough now, but Maya is still on the way there.` })
  await sleep(5000)
  await vanArrives()
  say({ step: 3, text: 'Blanket Run looks for a shelter that needs Maya’s blankets more, with the shortest detour.' })
  const proposal = await waitFor(
    (b) => b.reroutes.find((r) => r.from_shelter === VAN_SHELTER && r.status !== 'SUPERSEDED'),
    45,
    'No new shelter was suggested in time.',
  )
  await sleep(3000)

  const who = volunteerName(board, proposal.volunteer_id)
  show(proposal.volunteer_id)
  say({ step: 4, text: `${who} gets one question, with the distance and one tap to answer.` })
  await sleep(8000)
  say({ step: 4, text: await answer(proposal, who) })
  await sleep(6000)

  const findTrip = (b: Board) => b.claims.find((c) => c.claim_id === proposal.claim_id)
  const trip = findTrip(await look())
  if (!trip) throw new ApiError('NO_TRIP', `${who}’s trip is no longer on this board.`)
  const goal = shelterName(board, trip.shelter_id)
  say({ step: 5, text: `${who} reaches ${goal} and taps “Delivered”.` })
  await sleep(5000)
  // As above: the viewer may have tapped it first.
  const delivered = async () => findTrip(await look())?.status === 'DELIVERED'
  if (!(await delivered())) await unless(delivered, api.deliver(sid, trip.volunteer_id, trip.claim_id))
  await look()
  await sleep(2500)
  show(JUDGE)
  await settled()
  say({ step: 5, text: `${amount(trip.qty, trip.sku)} delivered to ${goal}. Every one of them is accounted for.` })

  /** Once the story has said its last word, no number may change by itself. So wait for every pickup timer. */
  async function settled(): Promise<void> {
    for (let left = LAST_TIMERS_S; left > 0; left--) {
      const open = (await look()).claims.filter((c) => c.status === 'CLAIMED')
      if (open.length === 0) return
      const until = Math.max(...open.map((c) => Date.parse(c.lease_expires_at!)))
      say({ step: 5, text: 'The last pickup timers run out. What nobody picked up goes back.', until })
      await sleep(1000)
    }
  }

  /** Rohit's claim of this round, made here or by another page. */
  async function abandoned(): Promise<Claim> {
    const before = await look()
    const earlier = latestNoShow(before)
    if (earlier) return earlier
    const plan = noShowClaim(before)
    if (!plan) throw new ApiError('NOTHING_LEFT', 'There is nothing left for Rohit to claim.')
    try {
      return (await api.claim(sid, NO_SHOW, { ...plan, story: true }, once('no-show'))).claim
    } catch (error) {
      // The other page was first, and saw the board a moment earlier.
      const theirs = codeOf(error) === 'KEY_REUSED' && latestNoShow(await look())
      if (!theirs) throw error
      return theirs
    }
  }

  async function vanArrives(): Promise<void> {
    for (let tries = 3; ; tries--) {
      const now = findNeed(await look(), VAN_SHELTER, 'BLANKET_WOOL')
      if (!now || now.requested_qty <= now.delivered_qty) return // it is already there
      try {
        await api.setNeed(sid, JUDGE, now.shelter_id, now.sku, { ...vanArrived(now), expected_version: now.version })
        return
      } catch (error) {
        if (codeOf(error) !== 'STALE_VERSION' || tries <= 1) throw error
      }
    }
  }

  /** Someone else may do the same thing at the same moment. Then the refusal does not matter. */
  async function unless(done: () => Promise<boolean>, work: Promise<unknown>): Promise<void> {
    try {
      await work
    } catch (error) {
      if (!(await done())) throw error
    }
  }

  async function answer({ reroute_id, volunteer_id }: Reroute, name: string): Promise<string> {
    const now = async () => (await look()).reroutes.find((r) => r.reroute_id === reroute_id)
    // The viewer may well have tapped the card already. That counts as the answer.
    const answered = async () => (await now())?.status !== 'PROPOSED'
    if (!(await answered())) await unless(answered, api.accept(sid, volunteer_id, reroute_id))
    const after = await now()
    if (after?.status !== 'ACCEPTED') return `${name} said no and keeps going to ${full}. That’s fine too.`
    const target = shelterName(board, after.to_shelter)
    return `${name} says yes. ${amount(after.qty, after.sku)} go to ${target}, where people need them tonight.`
  }
}
