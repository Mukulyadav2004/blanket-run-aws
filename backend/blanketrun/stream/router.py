"""Decide what a change in the table sets in motion."""

from aws_lambda_powertools import Logger
from boto3.dynamodb.types import TypeDeserializer

from blanketrun.stream import ports

logger = Logger()
_deserializer = TypeDeserializer()


def route(record: dict) -> None:
    """Handle one stream record. An exception means: deliver it again. Handling it twice is harmless."""
    change = record["dynamodb"]
    new = _plain(change.get("NewImage"))
    if not new:
        return  # a deletion, for example by TTL
    old = _plain(change.get("OldImage"))
    sid = new["PK"].split("#", 1)[1]

    if _is_new_claim(record["eventName"], new):
        claim_id = new["SK"].split("#", 1)[1]
        workflow_input = {"sid": sid, "claim_id": claim_id, "lease_expires_at": new["lease_expires_at"]}
        started = ports.start_lease(f"{sid}-{claim_id}", workflow_input)
        logger.info("Lease started" if started else "Lease was already started", extra=workflow_input)
    if _is_new_surplus(record["eventName"], old, new):
        ports.start_reconcile(
            {
                "sid": sid,
                "shelter_id": new["shelter_id"],
                "sku": new["sku"],
                "need_version": int(new["version"]),
            }
        )
    try:
        ports.publish(sid, new["entity_type"], new["SK"])
    except Exception:
        logger.exception("Publish failed; pages will catch up on their next poll")


def _is_new_claim(event_name: str, new: dict) -> bool:
    # The seeded claim is inserted as PICKED_UP, and must not get a lease.
    return event_name == "INSERT" and new["entity_type"] == "CLAIM" and new["status"] == "CLAIMED"


def _is_new_surplus(event_name: str, old: dict, new: dict) -> bool:
    """Only a shelter desk's edit raises the version, and only that can create a surplus."""
    return (
        event_name == "MODIFY"
        and new["entity_type"] == "SHELTER_NEED"
        and new["open_qty"] < 0
        and new["version"] > old["version"]
    )


def _plain(image: dict | None) -> dict:
    return {name: _deserializer.deserialize(value) for name, value in (image or {}).items()}
