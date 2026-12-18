"""Tonight's weather in each city, as WeatherFn last stored it. Shared by all sessions.

Code Frost is on when the coldest hour of the next 24 is at or below CODE_FROST_C. Without a fresh
reading the weather is unavailable, and Code Frost is off. The judge console can simulate a cold wave
for one session, which turns Code Frost on and leaves the reading as it is.
"""

from datetime import datetime, timedelta
from decimal import Decimal

from blanketrun.common.store import get_table
from blanketrun.common.timefmt import iso
from blanketrun.scenarios import SCENARIOS

CODE_FROST_C = 10  # in the plains, the India Meteorological Department counts 10 °C or less as a cold wave
STALE_AFTER = timedelta(minutes=90)  # three missed runs of the schedule


def save_low(city: str, low_c: float | None, now: datetime) -> None:
    """Store the coldest hour ahead, or None if the forecast could not be read."""
    item = {**_key(city), "entity_type": "WEATHER", "updated_at": iso(now)}
    if low_c is not None:
        item["low_c"] = Decimal(str(low_c))
    get_table().put_item(Item=item)


def load_weather(place: dict, now: datetime) -> dict:
    """Return {city, low_c, code_frost, updated_at}. low_c is None when the weather is unavailable."""
    item = get_table().get_item(Key=_key(place["city"]), ConsistentRead=True).get("Item", {})
    fresh = "low_c" in item and now - datetime.fromisoformat(item["updated_at"]) <= STALE_AFTER
    low_c = float(item["low_c"]) if fresh else None
    return {
        "city": place["name"],
        "low_c": low_c,
        "code_frost": low_c is not None and low_c <= CODE_FROST_C,
        "updated_at": item.get("updated_at"),
    }


def session_weather(meta: dict, now: datetime) -> dict:
    """The weather of a session's city, plus `simulated`: whether its Code Frost comes from the judge console."""
    weather = load_weather(SCENARIOS[meta["scenario"]].PLACE, now)
    simulated = meta.get("cold_wave", False)
    return {**weather, "code_frost": weather["code_frost"] or simulated, "simulated": simulated}


def _key(city: str) -> dict:
    return {"PK": f"WEATHER#{city}", "SK": "TONIGHT"}
