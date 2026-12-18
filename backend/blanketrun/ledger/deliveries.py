"""Pickup and delivery of a claim, each in one transaction."""

from datetime import timedelta

from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import BadState, Contention, LeaseExpired
from blanketrun.ledger.operations import move_quantity, need_key, read_claim, stock_key, update_claim
from blanketrun.ledger.tx import ConditionFailed, transact

CLAIM_FIELDS = (
    "hub_id",
    "shelter_id",
    "sku",
    "volunteer_id",
    "status",
    "created_at",
    "lease_expires_at",
    "picked_up_at",
    "delivery_due_at",
    "delivered_at",
    "rerouted_from",
    "simulated",
)
DELIVERABLE = ("PICKED_UP", "OVERDUE")


def get_claim(sid: str, claim_id: str) -> dict:
    item = read_claim(sid, claim_id)
    return {"claim_id": claim_id, "qty": int(item["qty"]), **{k: item[k] for k in CLAIM_FIELDS if k in item}}


def pickup(sid: str, claim_id: str, delivery_lease_s: int) -> dict:
    """CLAIMED -> PICKED_UP. The stock leaves the hub."""
    claim = get_claim(sid, claim_id)
    now = utc_now()
    changes = {
        "status": "PICKED_UP",
        "picked_up_at": iso(now),
        "delivery_due_at": iso(now + timedelta(seconds=delivery_lease_s)),
    }
    try:
        transact(
            [
                update_claim(
                    sid,
                    claim_id,
                    "SET #status = :status, picked_up_at = :at, delivery_due_at = :due",
                    "#status = :claimed",
                    {
                        ":status": changes["status"],
                        ":at": changes["picked_up_at"],
                        ":due": changes["delivery_due_at"],
                        ":claimed": "CLAIMED",
                    },
                ),
                move_quantity(sid, stock_key(claim), claim["qty"], take="reserved_qty", give="in_transit_qty"),
            ]
        )
    except ConditionFailed:
        status = get_claim(sid, claim_id)["status"]
        raise (LeaseExpired if status == "EXPIRED" else BadState)({"status": status}) from None
    return {**claim, **changes}


def deliver(sid: str, claim_id: str) -> dict:
    """PICKED_UP or OVERDUE -> DELIVERED. The pledge becomes a delivery, so open_qty does not change."""
    claim = get_claim(sid, claim_id)
    changes = {"status": "DELIVERED", "delivered_at": iso(utc_now())}
    try:
        transact(
            [
                update_claim(
                    sid,
                    claim_id,
                    "SET #status = :status, delivered_at = :at",
                    # The shelter is checked too: the need row below must be the one the claim points at.
                    "#status IN (:picked_up, :overdue) AND shelter_id = :shelter",
                    {
                        ":status": changes["status"],
                        ":at": changes["delivered_at"],
                        ":picked_up": DELIVERABLE[0],
                        ":overdue": DELIVERABLE[1],
                        ":shelter": claim["shelter_id"],
                    },
                ),
                move_quantity(sid, stock_key(claim), claim["qty"], take="in_transit_qty", give="delivered_qty"),
                move_quantity(sid, need_key(claim), claim["qty"], take="pledged_qty", give="delivered_qty"),
            ]
        )
    except ConditionFailed:
        status = get_claim(sid, claim_id)["status"]
        if status in DELIVERABLE:  # the claim moved to another shelter in between; a retry will see it
            raise Contention() from None
        raise BadState({"status": status}) from None
    return {**claim, **changes}
