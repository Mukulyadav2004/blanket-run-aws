"""A shelter desk sets how much of an item it needs."""

import os

from blanketrun.common.store import get_table, session_pk, to_attributes
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.errors import Contention, StaleVersion, UnknownItem
from blanketrun.ledger.tx import ConditionFailed, transact

MAX_RETRIES = 5
QUANTITIES = ("requested_qty", "pledged_qty", "delivered_qty", "open_qty", "version")


def set_need(
    sid: str,
    shelter_id: str,
    sku: str,
    requested_qty: int,
    expected_version: int | None = None,
    severity: str | None = None,
    cause: str | None = None,
) -> dict:
    """Set requested_qty and return {need, surplus_qty}. A cause marks the edit as simulated.

    Claims change pledged_qty without touching the version, so the write checks all three values it
    was computed from, and starts over if any of them moved.
    """
    for _ in range(MAX_RETRIES + 1):
        current, ttl = _read_need(sid, shelter_id, sku)
        if expected_version is not None and current["version"] != expected_version:
            raise StaleVersion({name: current[name] for name in QUANTITIES})
        need = {
            **current,
            "requested_qty": requested_qty,
            "open_qty": requested_qty - current["pledged_qty"] - current["delivered_qty"],
            "version": current["version"] + 1,
            "updated_at": iso(utc_now()),
        }
        try:
            transact([*_transaction(sid, current, need, severity), _audit(sid, current, need, ttl, severity, cause)])
        except ConditionFailed as failure:
            if failure.failed(1):  # there is no such shelter, only a need row (a storm)
                raise UnknownItem() from None
            continue
        return {"need": need, "surplus_qty": max(0, -need["open_qty"])}
    raise Contention()


def _read_need(sid: str, shelter_id: str, sku: str) -> tuple[dict, int]:
    key = {"PK": session_pk(sid), "SK": f"NEED#{shelter_id}#{sku}"}
    item = get_table().get_item(Key=key, ConsistentRead=True).get("Item")
    if item is None:
        raise UnknownItem()
    need = {"shelter_id": shelter_id, "sku": sku, **{name: int(item[name]) for name in QUANTITIES}}
    return need, int(item["ttl"])


def _transaction(sid: str, current: dict, need: dict, severity: str | None) -> list[dict]:
    table, pk = os.environ["TABLE_NAME"], session_pk(sid)
    shelter_values = {":at": need["updated_at"]}
    shelter_update = "SET need_updated_at = :at"
    if severity:
        shelter_values[":severity"] = severity
        shelter_update += ", severity = :severity"
    return [
        {
            "Update": {  # 0: need
                "TableName": table,
                "Key": to_attributes({"PK": pk, "SK": f"NEED#{need['shelter_id']}#{need['sku']}"}),
                "UpdateExpression": "SET requested_qty = :r, open_qty = :o, version = :next, updated_at = :at",
                "ConditionExpression": "pledged_qty = :p AND delivered_qty = :d AND version = :v",
                "ExpressionAttributeValues": to_attributes(
                    {
                        ":r": need["requested_qty"],
                        ":o": need["open_qty"],
                        ":next": need["version"],
                        ":at": need["updated_at"],
                        ":p": current["pledged_qty"],
                        ":d": current["delivered_qty"],
                        ":v": current["version"],
                    }
                ),
            }
        },
        {
            "Update": {  # 1: shelter
                "TableName": table,
                "Key": to_attributes({"PK": pk, "SK": f"SHELTER#{need['shelter_id']}"}),
                "UpdateExpression": shelter_update,
                "ConditionExpression": "attribute_exists(PK)",
                "ExpressionAttributeValues": to_attributes(shelter_values),
            }
        },
    ]


def _audit(sid: str, current: dict, need: dict, ttl: int, severity: str | None, cause: str | None) -> dict:
    """Part of the same transaction, so there is exactly one audit row per edit."""
    place = {name: need[name] for name in ("shelter_id", "sku", "requested_qty", "version")}
    extra = {name: value for name, value in (("severity", severity), ("cause", cause)) if value}
    row = {
        "PK": session_pk(sid),
        "SK": f"AUDIT#{need['updated_at']}#{need['shelter_id']}-{need['sku']}-v{need['version']}#NEED_SET",
        "entity_type": "AUDIT",
        "ttl": ttl,
        "action": "NEED_SET",
        "at": need["updated_at"],
        "previous_qty": current["requested_qty"],
        "simulated": cause is not None,
        **place,
        **extra,
    }
    return {"Put": {"TableName": os.environ["TABLE_NAME"], "Item": to_attributes(row)}}
