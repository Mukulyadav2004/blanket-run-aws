"""Claim stock from a hub for a shelter, in one transaction."""

import os
import time
import uuid
from datetime import timedelta

from blanketrun.common.metrics import count, milliseconds
from blanketrun.common.store import session_pk, to_attributes
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import Contention, NeedFilled, OutOfStock, UnknownItem
from blanketrun.ledger.tx import ConditionFailed, transact


def commit_claim(cmd: dict) -> dict:
    """Commit a claim and return {claim, lease_expires_at, retries}.

    cmd = {sid, actor, body: {hub_id, shelter_id, sku, qty}, pickup_lease_s, ttl, simulated}
    """
    started = time.perf_counter()
    try:
        result = _commit(cmd)
    except OutOfStock:
        count("ClaimOutOfStock")
        raise
    except Contention:
        count("ClaimContention503")
        raise
    count("ClaimCommitted")
    milliseconds("ClaimLatencyMs", (time.perf_counter() - started) * 1000)
    return result


def _commit(cmd: dict) -> dict:
    body, now = cmd["body"], utc_now()
    claim = {
        "claim_id": str(uuid.uuid4()),
        "hub_id": body["hub_id"],
        "shelter_id": body["shelter_id"],
        "sku": body["sku"],
        "qty": body["qty"],
        "volunteer_id": cmd["actor"],
        "status": "CLAIMED",
        "created_at": iso(now),
        "lease_expires_at": iso(now + timedelta(seconds=cmd["pickup_lease_s"])),
        "simulated": cmd["simulated"],
    }
    try:
        retries = transact(_transaction(cmd["sid"], claim, cmd["ttl"]))
    except ConditionFailed as failure:
        raise _refusal(failure) from None
    return {"claim": claim, "lease_expires_at": claim["lease_expires_at"], "retries": retries}


def _transaction(sid: str, claim: dict, ttl: int) -> list[dict]:
    table, pk = os.environ["TABLE_NAME"], session_pk(sid)
    qty = to_attributes({":q": claim["qty"]})
    attributes = {name: value for name, value in claim.items() if name != "claim_id"}
    return [
        {
            "Update": {  # 0: hub stock
                "TableName": table,
                "Key": to_attributes({"PK": pk, "SK": f"STOCK#{claim['hub_id']}#{claim['sku']}"}),
                "UpdateExpression": "SET available_qty = available_qty - :q, reserved_qty = reserved_qty + :q",
                "ConditionExpression": "available_qty >= :q",
                "ExpressionAttributeValues": qty,
                "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
            }
        },
        {
            "Put": {  # 1: claim
                "TableName": table,
                "Item": to_attributes(
                    {"PK": pk, "SK": f"CLAIM#{claim['claim_id']}", "entity_type": "CLAIM", "ttl": ttl, **attributes}
                ),
                "ConditionExpression": "attribute_not_exists(PK)",
            }
        },
        {
            "Update": {  # 2: shelter need
                "TableName": table,
                "Key": to_attributes({"PK": pk, "SK": f"NEED#{claim['shelter_id']}#{claim['sku']}"}),
                "UpdateExpression": "SET pledged_qty = pledged_qty + :q, open_qty = open_qty - :q",
                "ConditionExpression": "open_qty >= :q",
                "ExpressionAttributeValues": qty,
                "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
            }
        },
    ]


def _refusal(failure: ConditionFailed) -> Exception:
    for index, attribute, error in ((0, "available_qty", OutOfStock), (2, "open_qty", NeedFilled)):
        if failure.failed(index):
            current = failure.current_item(index)
            # A missing row also fails the condition, but then there is no item to report.
            return error({attribute: int(current[attribute]["N"])}) if current else UnknownItem()
    return failure
