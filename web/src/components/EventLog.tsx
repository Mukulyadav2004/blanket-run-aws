import { useState } from 'react'
import { useSession } from '../lib/session'
import { Button, Empty, Panel, SimulatedTag } from './ui'

const clock = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit', second: '2-digit' })

const LATEST = 5

export function EventLog() {
  const { board } = useSession()
  const [all, setAll] = useState(false)
  const events = all ? board.events : board.events.slice(0, LATEST)
  return (
    <Panel title="What happened">
      {board.events.length === 0 && <Empty>Nothing yet tonight.</Empty>}
      <ol className="grid gap-3" aria-live="polite" aria-label="Event log">
        {events.map((event) => (
          <li key={event.id} className="border-t border-rise pt-3 first:border-0 first:pt-0">
            <p>{event.text}</p>
            <p className="mt-0.5 flex items-center gap-2 text-sm text-mist">
              <time dateTime={event.at}>{clock.format(new Date(event.at))}</time>
              {event.simulated && <SimulatedTag />}
            </p>
          </li>
        ))}
      </ol>
      {board.events.length > LATEST && (
        <Button look="quiet" className="mt-4 w-full" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show all ${board.events.length}`}
        </Button>
      )}
    </Panel>
  )
}
