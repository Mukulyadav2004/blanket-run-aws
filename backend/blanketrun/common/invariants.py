"""Pure checks of the ledger invariants listed in AGENTS.md."""

from collections import defaultdict

RESERVED_STATUSES = {"CLAIMED"}
IN_TRANSIT_STATUSES = {"PICKED_UP", "OVERDUE"}
STOCK_BUCKETS = ("available_qty", "reserved_qty", "in_transit_qty", "delivered_qty")


def _sum_claims(claims: list[dict], place: str, statuses: set[str]) -> dict[tuple, int]:
    totals: dict[tuple, int] = defaultdict(int)
    for claim in claims:
        if claim["status"] in statuses:
            totals[(claim[place], claim["sku"])] += int(claim["qty"])
    return totals


def _compare(label: str, claimed: dict[tuple, int], recorded: dict[tuple, int]) -> list[str]:
    """Compare over the union of keys, so claims without a stock/need row are caught too."""
    return [
        f"{place}/{sku}: claims sum to {claimed.get((place, sku), 0)}, "
        f"{label} is {recorded.get((place, sku), 0)}"
        for place, sku in sorted(claimed.keys() | recorded.keys())
        if claimed.get((place, sku), 0) != recorded.get((place, sku), 0)
    ]


def _buckets(row: dict) -> dict[str, int]:
    return {name: int(row[name]) for name in STOCK_BUCKETS}


def _of_type(items: list[dict], entity_type: str) -> list[dict]:
    return [item for item in items if item["entity_type"] == entity_type]


def score(items: list[dict]) -> dict:
    """The checks on stock in numbers, for people: where everything is, and how many items are lost or promised twice.

    `lost` is above 0 exactly when the buckets of invariant 1 do not add up. `double_claims` counts items that claims
    hold but no hub has set aside (invariant 3), and stock that went below zero.
    """
    stock = [(row, _buckets(row)) for row in _of_type(items, "HUB_STOCK")]
    balance: dict[str, dict] = {}
    for row, buckets in stock:
        line = balance.setdefault(
            row["sku"], {"sku": row["sku"], "started": 0, "available": 0, "claimed": 0, "delivered": 0}
        )
        line["started"] += int(row["total_qty"])
        line["available"] += buckets["available_qty"]
        line["claimed"] += buckets["reserved_qty"] + buckets["in_transit_qty"]
        line["delivered"] += buckets["delivered_qty"]

    set_aside = {(row["hub_id"], row["sku"]): b["reserved_qty"] + b["in_transit_qty"] for row, b in stock}
    held = _sum_claims(_of_type(items, "CLAIM"), "hub_id", RESERVED_STATUSES | IN_TRANSIT_STATUSES)
    promised_twice = sum(max(0, qty - set_aside.get(place, 0)) for place, qty in held.items())
    return {
        "balance": list(balance.values()),
        "lost": sum(abs(sum(buckets.values()) - int(row["total_qty"])) for row, buckets in stock),
        "double_claims": promised_twice + sum(max(0, -buckets["available_qty"]) for _, buckets in stock),
    }


def check(items: list[dict]) -> list[dict]:
    stock = _of_type(items, "HUB_STOCK")
    needs = _of_type(items, "SHELTER_NEED")
    claims = _of_type(items, "CLAIM")

    stock_errors = []
    for row in stock:
        buckets = _buckets(row)
        where = f"{row['hub_id']}/{row['sku']}"
        if sum(buckets.values()) != int(row["total_qty"]):
            stock_errors.append(f"{where}: buckets sum to {sum(buckets.values())}, total_qty is {row['total_qty']}")
        negative = [name for name, qty in buckets.items() if qty < 0]
        if negative:
            stock_errors.append(f"{where}: negative {', '.join(negative)}")

    need_errors = []
    for row in needs:
        expected = int(row["requested_qty"]) - int(row["pledged_qty"]) - int(row["delivered_qty"])
        if int(row["open_qty"]) != expected:
            need_errors.append(f"{row['shelter_id']}/{row['sku']}: open_qty is {row['open_qty']}, expected {expected}")

    def recorded(rows: list[dict], place: str, field: str) -> dict[tuple, int]:
        return {(row[place], row["sku"]): int(row[field]) for row in rows}

    hub_errors = _compare(
        "reserved_qty",
        _sum_claims(claims, "hub_id", RESERVED_STATUSES),
        recorded(stock, "hub_id", "reserved_qty"),
    ) + _compare(
        "in_transit_qty",
        _sum_claims(claims, "hub_id", IN_TRANSIT_STATUSES),
        recorded(stock, "hub_id", "in_transit_qty"),
    )
    shelter_errors = _compare(
        "pledged_qty",
        _sum_claims(claims, "shelter_id", RESERVED_STATUSES | IN_TRANSIT_STATUSES),
        recorded(needs, "shelter_id", "pledged_qty"),
    )

    return [
        {"invariant": number, "ok": not errors, "detail": "; ".join(errors) or passed}
        for number, errors, passed in (
            (1, stock_errors, f"stock buckets add up for {len(stock)} hub+sku rows"),
            (2, need_errors, f"open_qty is correct for {len(needs)} shelter+sku rows"),
            (3, hub_errors, f"hub counters match {len(claims)} claims"),
            (4, shelter_errors, f"shelter pledges match {len(claims)} claims"),
        )
    ]
