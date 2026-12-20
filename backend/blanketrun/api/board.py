"""Turn the raw items of a session into the board response."""

from datetime import datetime

from blanketrun.api.best_shelter import add_best_shelter
from blanketrun.api.events import build_events
from blanketrun.api.tally import build_tally
from blanketrun.common.invariants import check, score
from blanketrun.common.store import public_row
from blanketrun.common.timefmt import iso
from blanketrun.common.weather import session_weather
from blanketrun.scenarios import SCENARIOS
from blanketrun.storm.ids import is_storm_place

# entity_type -> (board list, id attribute taken from the sort key)
SECTIONS = {
    "HUB": ("hubs", "hub_id"),
    "HUB_STOCK": ("stock", None),
    "SHELTER": ("shelters", "shelter_id"),
    "SHELTER_NEED": ("needs", None),
    "CLAIM": ("claims", "claim_id"),
    "REROUTE": ("reroutes", "reroute_id"),
}


# When somebody did something. Timers leave no mark here: a board that nobody touches does not stay young.
ACTIVITY = ("created_at", "picked_up_at", "delivered_at", "answered_at")


def _last_activity(items: list[dict]) -> str:
    times = [item[name] for item in items for name in ACTIVITY if name in item]
    return max(times + [item["at"] for item in items if item.get("action") == "NEED_SET"])


def _without_old_storms(items: list[dict]) -> list[dict]:
    """Keep only the rows of the latest storm. Run ids sort by time."""
    storm_hubs = [i["SK"].split("#", 1)[1] for i in items if i["entity_type"] == "HUB"]
    latest = max(filter(is_storm_place, storm_hubs), default=None)

    def is_old(item: dict) -> bool:
        if item["entity_type"] == "HUB":
            place = item["SK"].split("#")[1]
        else:
            place = item.get("hub_id") or item.get("shelter_id")
        return place is not None and is_storm_place(place) and place != latest

    return [item for item in items if not is_old(item)]


def build_board(sid: str, items: list[dict], now: datetime) -> dict | None:
    """Return the board, or None if the session has no META item."""
    meta = next((i for i in items if i["SK"] == "META"), None)
    if meta is None:
        return None

    scenario = SCENARIOS[meta["scenario"]]
    board = {
        "sid": sid,
        "round_id": meta.get("round_id", meta["created_at"]),  # older sessions have none
        "server_time": iso(now),
        "last_activity_at": _last_activity(items),
        "ai_enabled": meta["ai_enabled"],
        "volunteers": scenario.VOLUNTEERS,
        "weather": session_weather(meta, now),
        "hubs": [],
        "stock": [],
        "shelters": [],
        "needs": [],
        "claims": [],
        "reroutes": [],
    }
    storms = [item for item in items if item["entity_type"] == "STORM_RUN"]
    board["storm"] = public_row(max(storms, key=lambda storm: storm["SK"])) if storms else None
    board["events"] = build_events(items, board["volunteers"], board["server_time"])
    board["tally"] = build_tally(meta, items)
    board["safety"] = {"checks": check(items), **score(items)}  # every storm counts, not only the latest
    for item in _without_old_storms(items):
        section = SECTIONS.get(item["entity_type"])
        if section is None:
            continue
        name, id_attr = section
        board[name].append(public_row(item, id_attr))
    add_best_shelter(board, now)
    return board
