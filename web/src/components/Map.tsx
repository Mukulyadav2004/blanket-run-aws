import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { useEffect, useRef } from 'react'
import type { Board, Reroute } from '../lib/types'

const INDIA: L.LatLngTuple = [22, 79]

/** Where the hub and the shelters are. A proposed reroute is a dashed line from the old target to the new one. */
export function Map({ board, reroutes }: { board: Board; reroutes: Reroute[] }) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const drawn = useRef<L.LayerGroup | null>(null)

  useEffect(() => {
    const created = L.map(box.current!, { scrollWheelZoom: false, zoomControl: false, attributionControl: true })
    created.attributionControl.setPrefix(false)
    L.control.zoom({ position: 'topright' }).addTo(created)
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18,
      attribution: '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(created)
    const places = [...board.hubs, ...board.shelters].filter((p) => p.lat !== undefined && p.lon !== undefined)
    if (places.length) created.fitBounds(L.latLngBounds(places.map((p) => [p.lat!, p.lon!])), { padding: [44, 44] })
    else created.setView(INDIA, 4)
    drawn.current = L.layerGroup().addTo(created)
    map.current = created
    const resized = new ResizeObserver(() => created.invalidateSize())
    resized.observe(box.current!)
    return () => {
      resized.disconnect()
      created.remove()
    }
    // Places never move within a session, so the map is set up once.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [board.sid])

  useEffect(() => {
    const layer = drawn.current
    if (!layer) return
    layer.clearLayers()
    const at = (id: string) => {
      const shelter = board.shelters.find((s) => s.shelter_id === id)
      return shelter && L.latLng(shelter.lat, shelter.lon)
    }
    for (const reroute of reroutes) {
      const [from, to] = [at(reroute.from_shelter), at(reroute.to_shelter)]
      if (from && to) L.polyline([from, to], { color: '#ffb95e', weight: 4, dashArray: '2 9' }).addTo(layer)
    }
    for (const hub of board.hubs) {
      if (hub.lat === undefined || hub.lon === undefined) continue
      pin([hub.lat, hub.lon], 'map-hub', hub.name.split(' — ')[0]!).addTo(layer)
    }
    for (const shelter of board.shelters) {
      const critical = shelter.severity === 'CRITICAL'
      const name = shelter.name.split(' ')[0]!
      pin([shelter.lat, shelter.lon], critical ? 'map-critical' : 'map-shelter', critical ? `${name}, critical` : name).addTo(layer)
    }
  }, [board, reroutes])

  return (
    <figure className="overflow-hidden rounded-box bg-dusk">
      {/* Leaflet stacks its layers very high. "isolate" keeps them below the rest of the page. */}
      <div ref={box} className="isolate h-72 md:h-96" role="region" aria-label="Map of the hub and the shelters" />
      <figcaption className="px-4 py-2.5 text-mist">
        {reroutes.length > 0
          ? 'The dashed line goes from the shelter that is full to the one that needs these.'
          : 'The square is the hub. Amber shelters are critical.'}
      </figcaption>
    </figure>
  )
}

function pin(position: L.LatLngTuple, look: string, label: string): L.Marker {
  const icon = L.divIcon({ className: `map-pin ${look}`, iconSize: [18, 18] })
  const marker = L.marker(position, { icon, keyboard: false, interactive: false })
  const text = document.createElement('span')
  text.textContent = label
  return marker.bindTooltip(text, { permanent: true, direction: 'bottom', offset: [0, 8], className: 'map-label' })
}
