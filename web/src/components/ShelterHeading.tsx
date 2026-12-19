import { isStale } from '../lib/board'
import type { Shelter } from '../lib/types'
import { shortName } from '../lib/words'
import { StaleTag, Tag } from './ui'

/** The top of a shelter's card: how far it is, how urgent, and why it is the best pick if it is. */
export function ShelterHeading({ shelter, now }: { shelter: Shelter; now: number }) {
  const { name, severity, distance_km_from_hub: km, hub_name: hub, best_pick_reason: reason } = shelter
  return (
    <div className="mb-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-xl font-semibold">{name}</h3>
        <div className="flex flex-wrap gap-2">
          {reason && (
            <span className="inline-flex items-center rounded-md bg-paper px-2 py-0.5 text-sm font-semibold whitespace-nowrap text-night">
              Best pick
            </span>
          )}
          {severity === 'CRITICAL' && <Tag lamp>Critical</Tag>}
          {isStale(shelter, now) && <StaleTag />}
        </div>
      </div>
      {km != null && hub && (
        <p className="mt-1 text-mist">
          {km.toFixed(1)} km from {shortName(hub)}
        </p>
      )}
      {reason && <p>{reason}</p>}
    </div>
  )
}
