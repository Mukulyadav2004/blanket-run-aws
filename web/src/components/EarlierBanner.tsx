import { useSession } from '../lib/session'
import { ago } from '../lib/time'
import { Button } from './ui'

/** An old link shows an old evening. Say so, before anyone takes its numbers for tonight's. */
export function EarlierBanner() {
  const { board, earlier, keepBoard, startFresh } = useSession()
  if (!earlier) return null
  const since = Date.parse(board.server_time) - Date.parse(board.last_activity_at)
  return (
    <section aria-label="Old board" className="border-b border-line bg-rise">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-3">
        <div>
          <h2 className="text-xl font-bold">This board is from earlier</h2>
          <p className="text-mist">Last used {ago(since)}. Deliveries may look late, because nobody finished them.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button onClick={startFresh}>Start a fresh board</Button>
          <Button look="quiet" onClick={keepBoard}>
            Keep this one
          </Button>
        </div>
      </div>
    </section>
  )
}
