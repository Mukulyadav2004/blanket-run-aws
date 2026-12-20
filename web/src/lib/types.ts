export type Severity = 'NORMAL' | 'CRITICAL'
export type ClaimStatus = 'CLAIMED' | 'PICKED_UP' | 'OVERDUE' | 'DELIVERED' | 'EXPIRED'
export type RerouteStatus = 'PROPOSED' | 'ACCEPTED' | 'DECLINED' | 'SUPERSEDED'

export interface Volunteer {
  id: string
  name: string
}

export interface Hub {
  hub_id: string
  name: string
  lat?: number
  lon?: number
  simulated?: boolean
}

export interface Stock {
  hub_id: string
  sku: string
  total_qty: number
  available_qty: number
  reserved_qty: number
  in_transit_qty: number
  delivered_qty: number
}

export interface Shelter {
  shelter_id: string
  name: string
  lat: number
  lon: number
  severity: Severity
  need_updated_at: string
  /** Urgency against distance, for a volunteer who starts at the hub. Null when nobody can help here right now. */
  score: number | null
  distance_km_from_hub: number | null
  hub_name: string | null
  /** Set on the one shelter with the highest score. */
  best_pick_reason: string | null
}

export interface Need {
  shelter_id: string
  sku: string
  requested_qty: number
  pledged_qty: number
  delivered_qty: number
  open_qty: number
  version: number
}

export interface Claim {
  claim_id: string
  hub_id: string
  shelter_id: string
  sku: string
  qty: number
  volunteer_id: string
  status: ClaimStatus
  created_at: string
  lease_expires_at?: string
  delivery_due_at?: string
  rerouted_from?: string
  simulated: boolean
}

export interface Reroute {
  reroute_id: string
  claim_id: string
  volunteer_id: string
  from_shelter: string
  to_shelter: string
  sku: string
  qty: number
  detour_km: number
  stale: boolean
  decision_source: 'BEDROCK_NOVA' | 'GROQ' | 'DETERMINISTIC_FALLBACK'
  rationale: string
  volunteer_message: string
  status: RerouteStatus
  created_at: string
  expires_at: string
}

export interface StormReport {
  run_id: string
  unique: number
  stock: number
  committed: number
  out_of_stock: number
  other: Record<string, number>
  replays: number
  replays_ok: number
  conflict_retries: number
  p50_ms: number
  p95_ms: number
  /** Six checks of the storm, then the four ledger invariants. */
  invariants: { name: string; ok: boolean; detail: string }[]
  passed: boolean
}

export interface LogEvent {
  id: string
  at: string
  kind: string
  text: string
  simulated: boolean
}

/** A count, and how much of it came from the judge console. */
export interface Figure {
  total: number
  simulated: number
}

export interface Tally {
  delivered: Figure
  oversells_refused: Figure
  returned: Figure
  /** Items whose volunteer agreed to take them somewhere else. */
  redirected: Figure
}

/** The server's ledger checks on this whole board, storms included. */
export interface Safety {
  checks: { invariant: number; ok: boolean; detail: string }[]
  balance: { sku: string; started: number; available: number; claimed: number; delivered: number }[]
  lost: number
  double_claims: number
}

export interface Weather {
  city: string
  /** The coldest hour of the next 24, or null when the weather is unavailable. */
  low_c: number | null
  code_frost: boolean
  /** The judge console simulates a cold wave. low_c is still the real forecast. */
  simulated: boolean
}

export interface Board {
  weather: Weather
  sid: string
  /** New every time the board starts over. */
  round_id: string
  server_time: string
  /** When somebody last did something here. Timers do not count. */
  last_activity_at: string
  ai_enabled: boolean
  volunteers: Volunteer[]
  hubs: Hub[]
  stock: Stock[]
  shelters: Shelter[]
  needs: Need[]
  claims: Claim[]
  reroutes: Reroute[]
  storm: StormReport | null
  events: LogEvent[]
  tally: Tally
  /** Missing while the server is older than this page. */
  safety?: Safety
}
