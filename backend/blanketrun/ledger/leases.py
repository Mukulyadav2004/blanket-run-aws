"""What happens to a claim when one of its deadlines passes.

A result has changed=True only for the one call that made the change, however often the workflow retries.
"""

import os

from blanketrun.common.store import session_pk, to_attributes
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import ClaimNotFound, Contention
from blanketrun.ledger.operations import move_quantity, need_key, read_claim, stock_key, update_claim
from blanketrun.ledger.tx import ConditionFailed, transact

GONE = "GONE"  # the claim does not exist any more, for example after a reset


def expire_pickup(sid: str, claim_id: str) -> dict:
    """CLAIMED -> EXPIRED, and the stock goes back on the board.

    If the volunteer was faster, change nothing. Either way, return {status, delivery_due_at?, changed?}.
    """
    claim = _find(sid, claim_id)
    if claim is None or claim["status"] != "CLAIMED":
        return _state(claim)
    qty = int(claim["qty"])
    now = iso(utc_now())
    return _commit(
        sid,
        claim_id,
        "CLAIMED",
        "EXPIRED",
        [
            update_claim(
                sid,
                claim_id,
                "SET #status = :expired, expired_at = :at",
                # The shelter is checked too: the need row below must be the one the claim points at.
                "#status = :claimed AND shelter_id = :shelter",
                {":expired": "EXPIRED", ":at": now, ":claimed": "CLAIMED", ":shelter": claim["shelter_id"]},
            ),
            move_quantity(sid, stock_key(claim), qty, take="reserved_qty", give="available_qty"),
            move_quantity(sid, need_key(claim), qty, take="pledged_qty", give="open_qty"),
            _audit(sid, claim_id, "LEASE_EXPIRED", now, claim),
        ],
    )


def mark_overdue(sid: str, claim_id: str) -> dict:
    """PICKED_UP -> OVERDUE. Never restocks: the blankets are with the volunteer, not at the hub."""
    claim = _find(sid, claim_id)
    if claim is None or claim["status"] != "PICKED_UP":
        return _state(claim)
    now = iso(utc_now())
    return _commit(
        sid,
        claim_id,
        "PICKED_UP",
        "OVERDUE",
        [
            update_claim(
                sid,
                claim_id,
                "SET #status = :overdue",
                "#status = :picked_up",
                {":overdue": "OVERDUE", ":picked_up": "PICKED_UP"},
            ),
            _audit(sid, claim_id, "DELIVERY_OVERDUE", now, claim),
        ],
    )


def record_failure(sid: str, claim_id: str, error: dict) -> dict:
    """The workflow gave up. Leave a trace for the coordinator and change nothing else."""
    claim = _find(sid, claim_id)
    if claim is not None:
        audit = _audit(sid, claim_id, "LEASE_FAILED", iso(utc_now()), claim)
        audit["Put"]["Item"].update(to_attributes({"error": str(error.get("Error", "Unknown"))}))
        transact([audit])
    return _state(claim)


def _commit(sid: str, claim_id: str, before: str, after: str, items: list[dict]) -> dict:
    try:
        transact(items)
    except ConditionFailed:
        state = _state(_find(sid, claim_id))
        if state["status"] == before:  # something else about the claim moved; the caller tries again
            raise Contention() from None
        return state
    return {"status": after, "changed": True}


def _find(sid: str, claim_id: str) -> dict | None:
    try:
        return read_claim(sid, claim_id)
    except ClaimNotFound:
        return None


def _state(claim: dict | None) -> dict:
    if claim is None:
        return {"status": GONE}
    return {name: claim[name] for name in ("status", "delivery_due_at") if name in claim}


def _audit(sid: str, claim_id: str, action: str, at: str, claim: dict) -> dict:
    """Part of the same transaction, so there is exactly one audit row per change."""
    copied = {name: claim[name] for name in ("hub_id", "shelter_id", "sku", "qty", "volunteer_id", "simulated", "ttl")}
    return {
        "Put": {
            "TableName": os.environ["TABLE_NAME"],
            "Item": to_attributes(
                {
                    "PK": session_pk(sid),
                    "SK": f"AUDIT#{at}#{claim_id}#{action}",
                    "entity_type": "AUDIT",
                    "action": action,
                    "at": at,
                    "claim_id": claim_id,
                    **copied,
                }
            ),
        }
    }
