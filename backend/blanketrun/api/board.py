"""Turn the raw items of a session into the board response."""

from datetime import datetime

from blanketrun.api.events import build_events
from blanketrun.api.tally import build_tally
from blanketrun.common.store import public_row
from blanketrun.common.timefmt import iso
from blanketrun.scenarios import SCENARIOS
from blanketrun.storm.ids import is_storm_place

# In the plains, a cold wave starts when the night falls to 10 °C or below (IMD).
CODE_FROST_C = 10

# entity_type -> (board list, id attribute taken from the sort key)
SECTIONS = {
    "HUB": ("hubs", "hub_id"),
    "HUB_STOCK": ("stock", None),
    "SHELTER": ("shelters", "shelter_id"),
    "SHELTER_NEED": ("needs", None),
    "CLAIM": ("claims", "claim_id"),
    "REROUTE": ("reroutes", "reroute_id"),
}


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
    weather = scenario.WEATHER
    board = {
        "sid": sid,
        "server_time": iso(now),
        "ai_enabled": meta["ai_enabled"],
        "volunteers": scenario.VOLUNTEERS,
        "weather": {**weather, "code_frost": weather["temp_c"] <= CODE_FROST_C},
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
    for item in _without_old_storms(items):
        section = SECTIONS.get(item["entity_type"])
        if section is None:
            continue
        name, id_attr = section
        board[name].append(public_row(item, id_attr))
    return board
