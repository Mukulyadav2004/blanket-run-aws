"""What this session achieved, counted from stored rows only. Nothing is estimated."""

from collections.abc import Iterable


def build_tally(meta: dict, items: list[dict]) -> dict:
    """Each figure is {total, simulated}: how many there were, and how many of those the judge console made."""
    claims = {item["SK"]: item for item in items if item["entity_type"] == "CLAIM"}
    delivered = [claim for claim in claims.values() if claim["status"] == "DELIVERED"]
    returned = [i for i in items if i["entity_type"] == "AUDIT" and i["action"] == "LEASE_EXPIRED"]
    redirected = [
        {"qty": item["qty"], "simulated": claims.get(f"CLAIM#{item['claim_id']}", {}).get("simulated", False)}
        for item in items
        if item["entity_type"] == "REROUTE" and item["status"] == "ACCEPTED"
    ]
    real, simulated = int(meta.get("refused", 0)), int(meta.get("refused_simulated", 0))
    return {
        "delivered": _figure(delivered),
        "oversells_refused": {"total": real + simulated, "simulated": simulated},
        "returned": _figure(returned),
        "redirected": _figure(redirected),
    }


def _figure(rows: Iterable[dict]) -> dict:
    return {
        "total": sum(int(row["qty"]) for row in rows),
        "simulated": sum(int(row["qty"]) for row in rows if row["simulated"]),
    }
