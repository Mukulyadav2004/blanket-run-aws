import type { Board } from './types'

/** Who the visitor is acting as. It is sent as X-Actor and kept in the address bar as ?as=. */
export type View = 'volunteer' | 'desk' | 'judge'

export function viewOf(actor: string): View {
  if (actor.startsWith('vol:')) return 'volunteer'
  return actor.startsWith('desk:') ? 'desk' : 'judge'
}

const ACTOR = /^(judge|(vol|desk):[a-z0-9-]+)$/

/** Who the address names. Anything that cannot be an actor becomes Maya, because a bad X-Actor header stops every call. */
export const actorFrom = (param: string | null) => (param && ACTOR.test(param) ? param : 'vol:maya')

export const shelterOf = (actor: string) => actor.replace(/^desk:/, '')

export function personaName(board: Board, actor: string): string {
  if (viewOf(actor) === 'desk') return board.shelters.find((s) => s.shelter_id === shelterOf(actor))?.name ?? 'Shelter desk'
  return board.volunteers.find((v) => v.id === actor)?.name ?? 'Judge'
}

export function readParam(name: string): string | null {
  return new URLSearchParams(location.search).get(name)
}

export function writeParam(name: string, value: string): void {
  const url = new URL(location.href)
  url.searchParams.set(name, value)
  history.replaceState(null, '', url)
}
