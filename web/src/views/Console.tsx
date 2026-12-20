import { AbandonedPickup, ColdNight, MunicipalVan, Settings } from '../components/Simulations'
import { EventLog } from '../components/EventLog'
import { StormPanel } from '../components/StormPanel'
import { Tally } from '../components/Tally'
import { HubStock } from '../components/HubStock'
import { useSession } from '../lib/session'
import { LockContext, useLock } from '../lib/useAction'

export function Console() {
  const { playing } = useSession()
  const lock = useLock(playing ? 'story' : null)
  return (
    <div className="grid gap-4 md:gap-6">
      <div>
        <h2 className="text-2xl font-semibold">Judge console</h2>
        <p className="text-mist">
          {playing
            ? 'The story is using these controls. They’re yours again when it ends, or when you stop it.'
            : 'Break things on purpose and watch the numbers stay right. This board is yours alone.'}
        </p>
      </div>
      <Tally />
      <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
        <div className="grid gap-4">
          <LockContext value={lock}>
            <StormPanel />
            <div className="grid gap-4 lg:grid-cols-2">
              <AbandonedPickup />
              <MunicipalVan />
            </div>
            <ColdNight />
            <Settings />
          </LockContext>
        </div>
        <div className="grid gap-4">
          <EventLog />
          <HubStock />
        </div>
      </div>
    </div>
  )
}
