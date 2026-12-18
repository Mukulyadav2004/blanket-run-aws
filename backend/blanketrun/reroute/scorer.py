"""Pick which claims to move away from a full shelter, and where to. Pure functions, no I/O.

A volunteer's position is not tracked. Every distance is measured from the hub they picked up at,
so the detour is an estimate, not a route.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import asin, cos, radians, sin, sqrt

EARTH_RADIUS_KM = 6371.0
MAX_HUB_DISTANCE_KM = 10.0
STALE_AFTER = timedelta(hours=4)

SEVERITY_WEIGHT = {"CRITICAL": 2.0, "NORMAL": 1.0}
CODE_FROST_FACTOR = 1.5  # for CRITICAL shelters only, so a freezing night justifies a longer detour to them
STALE_FACTOR = 0.5


@dataclass(frozen=True)
class Option:
    shelter_id: str
    name: str
    open_qty: int
    detour_km: float
    severity: str
    stale: bool  # nobody confirmed this need lately: "Stale, verify"
    score: float


def haversine_km(a: dict, b: dict) -> float:
    """Great-circle distance between two places with lat and lon."""
    lat_a, lat_b = radians(float(a["lat"])), radians(float(b["lat"]))
    half_lat = (lat_b - lat_a) / 2
    half_lon = radians(float(b["lon"]) - float(a["lon"])) / 2
    h = sin(half_lat) ** 2 + cos(lat_a) * cos(lat_b) * sin(half_lon) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(h))


def rank_options(
    *, qty: int, hub: dict, source: dict, candidates: list[dict], now: datetime, code_frost: bool = False
) -> list[Option]:
    """Return the shelters that can take the whole claim, best first.

    Each candidate is {shelter_id, name, lat, lon, severity, need_updated_at, open_qty} for the claim's item.
    """
    source_km = haversine_km(hub, source)
    options = []
    for shelter in candidates:
        hub_km = haversine_km(hub, shelter)
        if shelter["open_qty"] < qty or hub_km > MAX_HUB_DISTANCE_KM:
            continue
        detour_km = max(0.0, hub_km - source_km)
        stale = now - datetime.fromisoformat(shelter["need_updated_at"]) > STALE_AFTER
        weight = SEVERITY_WEIGHT[shelter["severity"]]
        if code_frost and shelter["severity"] == "CRITICAL":
            weight *= CODE_FROST_FACTOR
        if stale:
            weight *= STALE_FACTOR
        options.append(
            Option(
                shelter_id=shelter["shelter_id"],
                name=shelter["name"],
                open_qty=shelter["open_qty"],
                detour_km=detour_km,
                severity=shelter["severity"],
                stale=stale,
                score=min(shelter["open_qty"], qty) * weight / (detour_km + 1),
            )
        )
    return sorted(options, key=lambda option: (-option.score, option.shelter_id))


def pick_excess(claims: list[dict], surplus: int) -> list[dict]:
    """Choose claims to move, biggest first, without moving more than the surplus. Claims are never split."""
    chosen = []
    for claim in sorted(claims, key=lambda claim: (-claim["qty"], claim["claim_id"])):
        if claim["qty"] <= surplus:
            chosen.append(claim)
            surplus -= claim["qty"]
    return chosen
