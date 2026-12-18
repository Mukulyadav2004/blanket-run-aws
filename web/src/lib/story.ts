import { ApiError, api as realApi } from './api'
import { NO_SHOW, noShowClaim } from './board'
import { editNeed, findNeed, vanArrived } from './needs'
import type { Board, Claim, Reroute } from './types'
import { amount, hubName, shelterName, volunteerName } from './words'

export const STEPS = 5
const VAN_SHELTER = 'a'
const JUDGE = 'judge'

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
  api?: Pick<typeof realApi, 'reset' | 'storm' | 'claim' | 'setNeed' | 'accept' | 'deliver'>
}

/** Nothing has happened on this board since it was made. */
export const isFresh = (board: Board) =>
  !board.storm &&
  board.reroutes.length === 0 &&
  board.claims.every((c) => c.status === 'PICKED_UP' && !c.lease_expires_at) &&
  board.needs.every((n) => n.version === 1)

/** Storm, abandoned pickup, van, reroute, delivery: all through the same calls that people's taps make. */
export async function playStory({ sid, look, show, say, sleep, api = realApi }: Stage): Promise<void> {
  /** Look once a second until there is something to see. */
  async function waitFor<T>(find: (board: Board) => T | undefined, seconds: number, otherwise: string): Promise<T> {
    for (let left = seconds; left > 0; left--) {
      const found = await look().then(find, () => undefined) // one missed look is no reason to stop
      if (found !== undefined) return found
      await sleep(1000)
    }
    throw new ApiError('TIMEOUT', otherwise)
  }

  show(JUDGE)
  let board = await look()
  if (!isFresh(board)) {
    say({ step: 1, text: 'First, this board goes back to the start of the evening.' })
    await api.reset(sid)
    board = await look()
    await sleep(2000)
  }

  say({ step: 1, text: 'A cold night. 45 volunteers reach for the same 10 blankets, all at once.' })
  await sleep(4000)
  const storm = await api.storm(sid)
  board = await look()
  say({
    step: 1,
    text: storm.passed
      ? `${storm.committed} got one, and ${storm.out_of_stock} were told right away that none are left. No blanket was promised twice.`
      : 'Something didn’t add up this time. The failed check is marked below.',
  })
  await sleep(8000)

  const plan = noShowClaim(board)
  if (!plan) throw new ApiError('NOTHING_LEFT', 'There is nothing left for Rohit to claim.')
  show(NO_SHOW)
  const { claim } = await api.claim(sid, NO_SHOW, plan)
  await look()
  const held = amount(claim.qty, claim.sku)
  say({
    step: 2,
    text: `Rohit claims ${held} and never comes. They’re held for one minute, then others can have them.`,
    until: Date.parse(claim.lease_expires_at!),
  })
  const leaseLeft = (c: Claim) => (Date.parse(c.lease_expires_at!) - Date.parse(c.created_at)) / 1000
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
  await editNeed(sid, JUDGE, need, vanArrived, look, api.setNeed)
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
  if (findTrip(await look())?.status !== 'DELIVERED') await api.deliver(sid, trip.volunteer_id, trip.claim_id)
  await look()
  await sleep(2500)
  show(JUDGE)
  say({ step: 5, text: `${amount(trip.qty, trip.sku)} delivered to ${goal}. Every one of them is accounted for.` })

  async function answer({ reroute_id, volunteer_id }: Reroute, name: string): Promise<string> {
    const now = async () => (await look()).reroutes.find((r) => r.reroute_id === reroute_id)
    // The viewer may well have tapped the card already. That counts as the answer.
    if ((await now())?.status === 'PROPOSED') await api.accept(sid, volunteer_id, reroute_id)
    const after = await now()
    if (after?.status !== 'ACCEPTED') return `${name} said no and keeps going to ${full}. That’s fine too.`
    const target = shelterName(board, after.to_shelter)
    return `${name} says yes. ${amount(after.qty, after.sku)} go to ${target}, where people need them tonight.`
  }
}
