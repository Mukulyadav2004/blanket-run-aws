"""Decide what a change in the table sets in motion."""

from aws_lambda_powertools import Logger
from boto3.dynamodb.types import TypeDeserializer

from blanketrun.common import ports
from blanketrun.common.store import get_table, load_session
from blanketrun.storm.ids import is_storm_place

logger = Logger()
_deserializer = TypeDeserializer()


def route(record: dict) -> str | None:
    """Handle one stream record and return the session that changed.

    An exception means: deliver it again. Handling it twice is harmless.
    """
    change = record["dynamodb"]
    new = _plain(change.get("NewImage"))
    if not new:
        return None  # a deletion, for example by TTL
    old = _plain(change.get("OldImage"))
    sid = new["PK"].split("#", 1)[1]

    if _is_new_claim(record["eventName"], new):
        claim_id = new["SK"].split("#", 1)[1]
        workflow_input = {"sid": sid, "claim_id": claim_id, "lease_expires_at": new["lease_expires_at"]}
        started = ports.start_lease(f"{sid}-{claim_id}", workflow_input)
        logger.info("Lease started" if started else "Lease was already started", extra=workflow_input)
    if _is_new_surplus(record["eventName"], old, new):
        ports.start_reconcile({"sid": sid, "shelter_id": new["shelter_id"], "sku": new["sku"]})
    if _room_opened(record["eventName"], old, new):
        for shelter_id in _shelters_with_surplus(sid, new["sku"]):
            # The coordinator heard about this surplus when it began, so only good news is worth telling now.
            ports.start_reconcile({"sid": sid, "shelter_id": shelter_id, "sku": new["sku"], "quiet": True})
    return sid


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


def _room_opened(event_name: str, old: dict, new: dict) -> bool:
    """A shelter can take more than before: its desk asked for more, or a claim or a proposal for it fell through."""
    if event_name != "MODIFY":
        return False
    if new["entity_type"] == "REROUTE":
        return (old["status"], new["status"]) == ("PROPOSED", "DECLINED")
    return (
        new["entity_type"] == "SHELTER_NEED"
        and new["open_qty"] > max(old["open_qty"], 0)
        and not is_storm_place(new["shelter_id"])  # never a place to reroute to
    )


def _shelters_with_surplus(sid: str, sku: str) -> list[str]:
    return [
        item["shelter_id"]
        for item in load_session(get_table(), sid)
        if item["entity_type"] == "SHELTER_NEED" and item["sku"] == sku and item["open_qty"] < 0
    ]


def _plain(image: dict | None) -> dict:
    return {name: _deserializer.deserialize(value) for name, value in (image or {}).items()}
