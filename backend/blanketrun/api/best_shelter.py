"""Which shelter a volunteer helps most tonight, for someone who starts at a hub.

Volunteers have no location, and every pickup is at a hub. So the reroute scorer ranks the shelters as if the trip
led from the hub to the hub: then the whole distance from the hub counts as the detour.
"""

from datetime import datetime

from blanketrun.reroute.scorer import Option, rank_options
from blanketrun.storm.ids import is_storm_place

NOT_RANKED = {"score": None, "distance_km_from_hub": None, "hub_name": None, "best_pick_reason": None}


def add_best_shelter(board: dict, now: datetime) -> None:
    """Add the fields of NOT_RANKED to every shelter. They stay None where a volunteer cannot help right now:
    nothing is needed, no hub has the item, or the shelter is too far from the hub."""
    hubs = {hub["hub_id"]: hub for hub in board["hubs"]}
    best: dict[str, tuple[Option, str]] = {}
    for sku in sorted({need["sku"] for need in board["needs"]}):
        hub = _hub_with_most(board["stock"], hubs, sku)
        if hub is None:
            continue
        open_qty = {need["shelter_id"]: need["open_qty"] for need in board["needs"] if need["sku"] == sku}
        options = rank_options(
            qty=1,  # any open need counts, so the score is urgency against distance
            hub=hub,
            source=hub,
            candidates=[{**s, "open_qty": open_qty.get(s["shelter_id"], 0)} for s in board["shelters"]],
            now=now,
            code_frost=board["weather"]["code_frost"],
        )
        for option in options:
            if option.shelter_id not in best or option.score > best[option.shelter_id][0].score:
                best[option.shelter_id] = (option, hub["name"])

    ranked = sorted((option for option, _ in best.values()), key=lambda option: (-option.score, option.shelter_id))
    for shelter in board["shelters"]:
        shelter.update(NOT_RANKED)
        if shelter["shelter_id"] in best:
            option, hub_name = best[shelter["shelter_id"]]
            shelter.update(score=option.score, distance_km_from_hub=round(option.detour_km, 1), hub_name=hub_name)
            if option is ranked[0]:
                shelter["best_pick_reason"] = _reason(ranked)


def _hub_with_most(stock: list[dict], hubs: dict[str, dict], sku: str) -> dict | None:
    """The hub whose stock the volunteer's page offers. Storm hubs belong to the storm only."""
    rows = [
        row for row in stock if row["sku"] == sku and row["available_qty"] > 0 and not is_storm_place(row["hub_id"])
    ]
    return hubs[max(rows, key=lambda row: row["available_qty"])["hub_id"]] if rows else None


def _reason(ranked: list[Option]) -> str:
    """Why the first one won, in words that are true for the numbers next to it."""
    top = ranked[0]
    extra_km = top.detour_km - min(option.detour_km for option in ranked)
    critical = top.severity == "CRITICAL"
    if extra_km < 0.05:  # no difference in the distances as shown
        return "Critical, closest" if critical else "Closest to the hub"
    if critical:
        return f"Critical, worth {extra_km:.1f} km more"
    return "Closest with a recently confirmed need"  # only a stale need lets a normal shelter win from further away
