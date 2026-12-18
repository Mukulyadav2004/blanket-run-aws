import { AbandonedPickup, MunicipalVan, Settings } from '../components/Simulations'
import { EventLog } from '../components/EventLog'
import { StormPanel } from '../components/StormPanel'
import { HubStock } from '../components/HubStock'

export function Console() {
  return (
    <div className="grid gap-4 md:grid-cols-[minmax(0,1fr)_minmax(0,25rem)] md:items-start md:gap-6">
      <div className="grid gap-4">
        <div>
          <h2 className="text-2xl font-semibold">Judge console</h2>
          <p className="text-mist">Break things on purpose and watch the numbers stay right. This board is yours alone.</p>
        </div>
        <StormPanel />
        <div className="grid gap-4 lg:grid-cols-2">
          <AbandonedPickup />
          <MunicipalVan />
        </div>
        <Settings />
      </div>
      <div className="grid gap-4">
        <EventLog />
        <HubStock />
      </div>
    </div>
  )
}
