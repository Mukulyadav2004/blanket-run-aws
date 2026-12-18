"""A fresh hub and need for each storm, so that storms never disturb each other or the scenario."""

from blanketrun.common.store import get_table, session_pk, write_items
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.storm.ids import PREFIX

SKU = "BLANKET_WOOL"
NEED_QTY = 100  # more than any storm claims, so stock is the only limit


def open_storm_hub(sid: str, run: str, stock: int, ttl: int) -> str:
    """Create the hub and the need, and return the id they share."""
    place = f"{PREFIX}{run}"
    write_items(get_table(), _seed(sid, place, stock, ttl))
    return place


def _seed(sid: str, place: str, stock: int, ttl: int) -> list[dict]:
    """A hub with stock and a need. There is no SHELTER row, so a storm is never a place to reroute to."""
    common = {"PK": session_pk(sid), "ttl": ttl, "simulated": True}
    return [
        {**common, "SK": f"HUB#{place}", "entity_type": "HUB", "name": "Storm Hub"},
        {
            **common,
            "SK": f"STOCK#{place}#{SKU}",
            "entity_type": "HUB_STOCK",
            "hub_id": place,
            "sku": SKU,
            "total_qty": stock,
            "available_qty": stock,
            "reserved_qty": 0,
            "in_transit_qty": 0,
            "delivered_qty": 0,
        },
        {
            **common,
            "SK": f"NEED#{place}#{SKU}",
            "entity_type": "SHELTER_NEED",
            "shelter_id": place,
            "sku": SKU,
            "requested_qty": NEED_QTY,
            "pledged_qty": 0,
            "delivered_qty": 0,
            "open_qty": NEED_QTY,
            "version": 1,
            "updated_at": iso(utc_now()),
        },
    ]
