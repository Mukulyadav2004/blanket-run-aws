import { useSession } from '../lib/session'
import { Empty, Panel, SimulatedTag } from './ui'

const clock = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit', second: '2-digit' })

export function EventLog() {
  const { board } = useSession()
  return (
    <Panel title="What happened">
      {board.events.length === 0 && <Empty>Nothing yet tonight.</Empty>}
      <ol
        className="grid max-h-[34rem] gap-3 overflow-y-auto overscroll-contain"
        aria-live="polite"
        tabIndex={0}
        aria-label="Event log"
      >
        {board.events.map((event) => (
          <li key={event.id} className="border-t border-rise pt-3 first:border-0 first:pt-0">
            <p>{event.text}</p>
            <p className="mt-0.5 flex items-center gap-2 text-sm text-mist">
              <time dateTime={event.at}>{clock.format(new Date(event.at))}</time>
              {event.simulated && <SimulatedTag />}
            </p>
          </li>
        ))}
      </ol>
    </Panel>
  )
}
