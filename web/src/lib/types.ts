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
  decision_source: 'BEDROCK_NOVA' | 'DETERMINISTIC_FALLBACK'
  rationale: string
  volunteer_message: string
  status: RerouteStatus
  created_at: string
  expires_at: string
}

export interface Board {
  sid: string
  server_time: string
  ai_enabled: boolean
  volunteers: Volunteer[]
  hubs: Hub[]
  stock: Stock[]
  shelters: Shelter[]
  needs: Need[]
  claims: Claim[]
  reroutes: Reroute[]
}
