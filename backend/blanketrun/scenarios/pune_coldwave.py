"""Scenario "pune-coldwave": one hub, four fictional shelters, one delivery already on the road."""

import secrets
from datetime import datetime, timedelta
from decimal import Decimal

from blanketrun.common.store import session_pk
from blanketrun.common.timefmt import iso

NAME = "pune-coldwave"
CITY = "pune"
PLACE = {"city": CITY, "name": "Pune", "lat": 18.52, "lon": 73.86}  # where WeatherFn looks up the forecast
# Ids match claim.volunteer_id and the X-Actor header.
VOLUNTEERS = [
    {"id": f"vol:{name.lower()}", "name": name}
    for name in ("Maya", "Arjun", "Sana", "Rohit", "Priya", "Kabir")
]

PICKUP_LEASE_S = 60
DELIVERY_LEASE_S = 120
SESSION_TTL = timedelta(hours=48)
# Far out, so the seeded delivery does not turn OVERDUE while someone explores the demo.
SEED_DELIVERY_DUE = timedelta(hours=6)


def build(sid: str, now: datetime) -> list[dict]:
    """Return every DynamoDB item of a fresh session."""
    pk = session_pk(sid)
    ttl = int((now + SESSION_TTL).timestamp())
    now_iso = iso(now)
    stale_iso = iso(now - timedelta(hours=5))

    def item(sk: str, entity_type: str, **attrs) -> dict:
        return {"PK": pk, "SK": sk, "entity_type": entity_type, "ttl": ttl, **attrs}

    def stock(hub: str, sku: str, total: int, available: int, in_transit: int = 0) -> dict:
        return item(
            f"STOCK#{hub}#{sku}",
            "HUB_STOCK",
            hub_id=hub,
            sku=sku,
            total_qty=total,
            available_qty=available,
            reserved_qty=0,
            in_transit_qty=in_transit,
            delivered_qty=0,
        )

    def shelter(id: str, name: str, lat: str, lon: str, severity: str, updated_at: str = now_iso) -> dict:
        return item(
            f"SHELTER#{id}",
            "SHELTER",
            name=name,
            lat=Decimal(lat),
            lon=Decimal(lon),
            city=CITY,
            severity=severity,
            need_updated_at=updated_at,
        )

    def need(
        shelter_id: str, sku: str, requested: int, open_: int, pledged: int = 0, updated_at: str = now_iso
    ) -> dict:
        return item(
            f"NEED#{shelter_id}#{sku}",
            "SHELTER_NEED",
            shelter_id=shelter_id,
            sku=sku,
            requested_qty=requested,
            pledged_qty=pledged,
            delivered_qty=0,
            open_qty=open_,
            version=1,
            updated_at=updated_at,
        )

    return [
        item(
            "META",
            "SESSION",
            scenario=NAME,
            created_at=now_iso,
            round_id=secrets.token_hex(8),  # new with every reset
            ai_enabled=True,
            pickup_lease_s=PICKUP_LEASE_S,
            delivery_lease_s=DELIVERY_LEASE_S,
        ),
        item(
            "HUB#alpha",
            "HUB",
            name="Hub Alpha — Deccan collection point",
            lat=Decimal("18.5167"),
            lon=Decimal("73.8411"),
            city=CITY,
        ),
        stock("alpha", "BLANKET_WOOL", total=40, available=25, in_transit=15),
        stock("alpha", "JACKET_CHILD", total=12, available=12),
        shelter("a", "Shivajinagar Night Shelter", "18.5308", "73.8475", "NORMAL"),
        need("a", "BLANKET_WOOL", requested=20, pledged=15, open_=5),
        shelter("b", "Swargate Bus Stand Shelter", "18.5018", "73.8636", "CRITICAL"),
        need("b", "BLANKET_WOOL", requested=25, open_=25),
        need("b", "JACKET_CHILD", requested=8, open_=8),
        shelter("c", "Hadapsar Community Hall", "18.5089", "73.9260", "NORMAL"),
        need("c", "BLANKET_WOOL", requested=10, open_=10),
        # Stale on purpose: nobody has updated this shelter's need for five hours.
        shelter("d", "Yerawada Shelter", "18.5523", "73.8930", "NORMAL", updated_at=stale_iso),
        need("d", "BLANKET_WOOL", requested=0, open_=0, updated_at=stale_iso),
        item(
            "CLAIM#seed-maya",
            "CLAIM",
            hub_id="alpha",
            shelter_id="a",
            sku="BLANKET_WOOL",
            qty=15,
            volunteer_id="vol:maya",
            status="PICKED_UP",
            created_at=now_iso,
            delivery_due_at=iso(now + SEED_DELIVERY_DUE),
            simulated=False,
        ),
    ]
