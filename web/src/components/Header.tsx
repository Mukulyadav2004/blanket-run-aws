import { useEffect } from 'react'
import { shelterOf, viewOf, type View } from '../lib/persona'
import { useSession } from '../lib/session'
import { Tag } from './ui'

const CONNECTION = {
  connecting: { label: 'Connecting…', dot: 'animate-pulse bg-mist', title: 'Setting up live updates' },
  live: { label: 'Live', dot: 'bg-paper', title: 'Changes show up at once' },
  polling: { label: 'Polling', dot: 'border border-mist', title: 'This page checks for changes every 3 seconds' },
}

const TABS: { view: View; label: string }[] = [
  { view: 'volunteer', label: 'Volunteer' },
  { view: 'desk', label: 'Shelter desk' },
  { view: 'judge', label: 'Judge console' },
]

/** The persona to become when a tab is opened: the last one used there. */
const lastUsed: Record<View, string> = { volunteer: 'vol:maya', desk: 'desk:a', judge: 'judge' }

export function Header() {
  const { actor, offline, connection, board } = useSession()
  const { label, dot, title } = CONNECTION[connection]
  const known = knownActor(actor, board.volunteers, board.shelters)
  useEffect(() => {
    if (known) lastUsed[viewOf(actor)] = actor
  }, [known, actor])
  return (
    <header className="border-b border-rise">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <div className="flex items-center gap-2.5">
          <img src="/icon.svg" alt="" width="30" height="30" />
          <h1 className="text-xl font-bold">Blanket Run</h1>
        </div>
        <Tag>Demo data</Tag>
        {offline ? (
          <span role="status" className="text-lamp">
            Reconnecting…
          </span>
        ) : (
          <span
            className="flex items-center gap-1.5 text-sm text-mist"
            title={title}
          >
            <i className={`size-2 rounded-full ${dot}`} />
            {label}
          </span>
        )}
        <div className="hidden md:block">
          <Tabs />
        </div>
        <div className="w-full sm:ml-auto sm:w-auto">
          <PersonaSwitcher />
        </div>
      </div>
    </header>
  )
}

export function Tabs({ stretch = false }: { stretch?: boolean }) {
  const { actor, setActor } = useSession()
  return (
    <nav aria-label="Views" className="flex gap-1">
      {TABS.map(({ view, label }) => {
        const current = viewOf(actor) === view
        return (
          <button
            key={view}
            type="button"
            aria-current={current ? 'page' : undefined}
            onClick={() => setActor(lastUsed[view])}
            className={`min-h-12 rounded-[10px] font-semibold whitespace-nowrap ${stretch ? 'flex-auto px-2' : 'px-3'} ${
              current ? 'bg-rise text-paper' : 'text-mist hover:text-paper'
            }`}
          >
            {label}
          </button>
        )
      })}
    </nav>
  )
}

function PersonaSwitcher() {
  const { board, actor, setActor } = useSession()
  return <PersonaSelect board={board} actor={actor} setActor={setActor} />
}

type Persona = Pick<ReturnType<typeof useSession>, 'board' | 'actor' | 'setActor'>

/** There is no sign-in: whoever is chosen here is simulated, and the label says so. */
export function PersonaSelect({ board, actor, setActor }: Persona) {
  return (
    <label className="flex items-center gap-2">
      <span className="text-sm whitespace-nowrap text-mist">Demo persona (SIMULATED)</span>
      <select
        value={actor}
        onChange={(event) => setActor(event.target.value)}
        className="min-h-11 min-w-0 flex-1 truncate rounded-[10px] border border-line bg-dusk px-2 font-semibold sm:w-40 sm:flex-none"
      >
        <optgroup label="Volunteers">
          {board.volunteers.map((v) => (
            <option key={v.id} value={v.id}>
              {v.name}
            </option>
          ))}
        </optgroup>
        <optgroup label="Shelter desks">
          {board.shelters.map((s) => (
            <option key={s.shelter_id} value={`desk:${s.shelter_id}`}>
              {s.name}
            </option>
          ))}
        </optgroup>
        <optgroup label="Judging">
          <option value="judge">Judge</option>
        </optgroup>
      </select>
    </label>
  )
}

/** An address can name anyone. Fall back to Maya if this session has no such person. */
export function knownActor(actor: string, volunteers: { id: string }[], shelters: { shelter_id: string }[]): boolean {
  const view = viewOf(actor)
  if (view === 'volunteer') return volunteers.some((v) => v.id === actor)
  if (view === 'desk') return shelters.some((s) => s.shelter_id === shelterOf(actor))
  return actor === 'judge'
}
