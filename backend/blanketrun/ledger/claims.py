"""Claim stock from a hub for a shelter, in one idempotent transaction."""

import os
import time
import uuid
from datetime import timedelta

from aws_lambda_powertools.utilities.idempotency import (
    DynamoDBPersistenceLayer,
    IdempotencyConfig,
    idempotent_function,
)

from blanketrun.common.metrics import count, milliseconds
from blanketrun.common.store import CLIENT_CONFIG, session_pk, to_attributes
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import Contention, KeyRequired, NeedFilled, OutOfStock, UnknownItem
from blanketrun.ledger.tx import ConditionFailed, transact


def _mark_replay(response: dict, _record) -> dict:
    response["replayed"] = True
    return response


idempotency_config = IdempotencyConfig(
    event_key_jmespath="[sid, actor, idem_key]",
    payload_validation_jmespath="body",
    raise_on_no_idempotency_key=True,
    expires_after_seconds=3600,
    response_hook=_mark_replay,
)
persistence = DynamoDBPersistenceLayer(table_name=os.environ["IDEMPOTENCY_TABLE"], boto_config=CLIENT_CONFIG)


def commit_claim(cmd: dict) -> dict:
    """Commit a claim and return {claim, lease_expires_at, retries}.

    Repeating a committed command returns the first result with replayed=True. A refused command
    leaves no record, so the same key can be tried again.

    cmd = {sid, actor, idem_key, body: {hub_id, shelter_id, sku, qty}, pickup_lease_s, ttl, simulated}
    """
    if not cmd["idem_key"]:  # Powertools only notices when every part of the key is missing
        raise KeyRequired()
    started = time.perf_counter()
    try:
        result = _commit(cmd=cmd)
    except OutOfStock:
        count("ClaimOutOfStock")
        raise
    except Contention:
        count("ClaimContention503")
        raise
    if not result.get("replayed"):
        count("ClaimCommitted")
        milliseconds("ClaimLatencyMs", (time.perf_counter() - started) * 1000)
    return result


@idempotent_function(data_keyword_argument="cmd", config=idempotency_config, persistence_store=persistence)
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


# Powertools configures the layer on first use and marks it ready before its settings are in place.
# With the storm's threads, a claim could then be stored under the wrong key. So configure it here.
persistence.configure(idempotency_config, f"{_commit.__module__}.{_commit.__qualname__}")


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
            if not current:  # a missing row fails the condition too
                return UnknownItem()
            live = {attribute: int(current[attribute]["N"])}
            return error(live, failure.conflicts)
    return failure
