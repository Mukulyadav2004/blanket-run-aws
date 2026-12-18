"""Pickup and delivery of a claim, each in one transaction."""

import os
from datetime import timedelta

from blanketrun.common.store import get_table, session_pk, to_attributes
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import BadState, ClaimNotFound, Contention, LeaseExpired
from blanketrun.ledger.tx import ConditionFailed, transact

CLAIM_FIELDS = (
    "hub_id",
    "shelter_id",
    "sku",
    "volunteer_id",
    "status",
    "created_at",
    "lease_expires_at",
    "delivery_due_at",
    "delivered_at",
    "simulated",
)
DELIVERABLE = ("PICKED_UP", "OVERDUE")


def get_claim(sid: str, claim_id: str) -> dict:
    key = {"PK": session_pk(sid), "SK": f"CLAIM#{claim_id}"}
    item = get_table().get_item(Key=key, ConsistentRead=True).get("Item")
    if item is None:
        raise ClaimNotFound()
    return {"claim_id": claim_id, "qty": int(item["qty"]), **{k: item[k] for k in CLAIM_FIELDS if k in item}}


def pickup(sid: str, claim_id: str, delivery_lease_s: int) -> dict:
    """CLAIMED -> PICKED_UP. The stock leaves the hub."""
    claim = get_claim(sid, claim_id)
    changes = {"status": "PICKED_UP", "delivery_due_at": iso(utc_now() + timedelta(seconds=delivery_lease_s))}
    try:
        transact(
            [
                _update_claim(
                    sid,
                    claim_id,
                    "SET #status = :status, delivery_due_at = :due",
                    "#status = :claimed",
                    {":status": changes["status"], ":due": changes["delivery_due_at"], ":claimed": "CLAIMED"},
                ),
                _update(
                    sid,
                    f"STOCK#{claim['hub_id']}#{claim['sku']}",
                    "SET reserved_qty = reserved_qty - :q, in_transit_qty = in_transit_qty + :q",
                    claim["qty"],
                ),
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
                _update_claim(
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
                _update(
                    sid,
                    f"STOCK#{claim['hub_id']}#{claim['sku']}",
                    "SET in_transit_qty = in_transit_qty - :q, delivered_qty = delivered_qty + :q",
                    claim["qty"],
                ),
                _update(
                    sid,
                    f"NEED#{claim['shelter_id']}#{claim['sku']}",
                    "SET pledged_qty = pledged_qty - :q, delivered_qty = delivered_qty + :q",
                    claim["qty"],
                ),
            ]
        )
    except ConditionFailed:
        status = get_claim(sid, claim_id)["status"]
        if status in DELIVERABLE:  # the claim moved to another shelter in between; a retry will see it
            raise Contention() from None
        raise BadState({"status": status}) from None
    return {**claim, **changes}


def _update(sid: str, sk: str, expression: str, qty: int) -> dict:
    return {
        "Update": {
            "TableName": os.environ["TABLE_NAME"],
            "Key": to_attributes({"PK": session_pk(sid), "SK": sk}),
            "UpdateExpression": expression,
            "ExpressionAttributeValues": to_attributes({":q": qty}),
            "ConditionExpression": "attribute_exists(PK)",
        }
    }


def _update_claim(sid: str, claim_id: str, expression: str, condition: str, values: dict) -> dict:
    return {
        "Update": {
            "TableName": os.environ["TABLE_NAME"],
            "Key": to_attributes({"PK": session_pk(sid), "SK": f"CLAIM#{claim_id}"}),
            "UpdateExpression": expression,
            "ConditionExpression": condition,
            "ExpressionAttributeNames": {"#status": "status"},
            "ExpressionAttributeValues": to_attributes(values),
        }
    }
