"""Put a reroute proposal into words."""

from typing import NamedTuple

from blanketrun.reroute.scorer import Option

ITEM_WORDS = {"BLANKET_WOOL": "blankets", "JACKET_ADULT": "jackets", "JACKET_CHILD": "kids' jackets"}


class Plan(NamedTuple):
    choice: int  # index into the options
    rationale: str
    volunteer_message: str
    source: str


def template_plan(options: list[Option], sku: str) -> Plan:
    """The best-scored option, in fixed words."""
    best = options[0]
    item = ITEM_WORDS.get(sku, "items")
    return Plan(
        choice=0,
        rationale=f"Highest score: {best.open_qty} needed, {best.detour_km:.1f} km extra.",
        volunteer_message=f"{best.name} ko abhi {item} chahiye — sirf {best.detour_km:.1f} km extra. Wahan le jaoge?",
        source="DETERMINISTIC_FALLBACK",
    )
