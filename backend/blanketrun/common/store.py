"""DynamoDB access for session partitions."""

import os
from decimal import Decimal
from functools import lru_cache

import boto3
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config

from blanketrun.storm.ids import is_storm_place

# The storm uses one connection per thread.
CLIENT_CONFIG = Config(max_pool_connections=64, retries={"mode": "standard", "max_attempts": 3})

_serializer = TypeSerializer()


def session_pk(sid: str) -> str:
    return f"SESS#{sid}"


@lru_cache(maxsize=1)
def get_table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


@lru_cache(maxsize=1)
def get_client():
    """Low-level client, for transactions. Unlike the table resource, it can be shared between threads."""
    return boto3.client("dynamodb", config=CLIENT_CONFIG)


def to_attributes(values: dict) -> dict:
    """Convert plain values to DynamoDB attribute values."""
    return {name: _serializer.serialize(value) for name, value in values.items()}


def public_row(item: dict, id_attribute: str | None = None) -> dict:
    """An item as the API shows it: plain numbers, no keys, and the id from the sort key if asked for."""
    row = {name: _plain(value) for name, value in item.items() if name not in ("PK", "SK")}
    if id_attribute:
        row[id_attribute] = item["SK"].split("#", 1)[1]
    return row


def _plain(value):
    if isinstance(value, dict):
        return {name: _plain(inner) for name, inner in value.items()}
    if isinstance(value, list):
        return [_plain(inner) for inner in value]
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def load_meta(sid: str) -> dict | None:
    key = {"PK": session_pk(sid), "SK": "META"}
    return get_table().get_item(Key=key, ConsistentRead=True).get("Item")


def set_switch(sid: str, name: str, enabled: bool) -> None:
    """Set a yes/no setting of one session: ai_enabled or cold_wave."""
    get_table().update_item(
        Key={"PK": session_pk(sid), "SK": "META"},
        UpdateExpression="SET #switch = :enabled",
        ConditionExpression="attribute_exists(PK)",
        ExpressionAttributeNames={"#switch": name},
        ExpressionAttributeValues={":enabled": enabled},
    )


def count_refused(sid: str, number: int, simulated: bool) -> None:
    """Count claims that were refused because the stock was gone. The total is shown on the board."""
    if number:
        get_table().update_item(
            Key={"PK": session_pk(sid), "SK": "META"},
            UpdateExpression="ADD #counter :number",
            ConditionExpression="attribute_exists(PK)",
            ExpressionAttributeNames={"#counter": "refused_simulated" if simulated else "refused"},
            ExpressionAttributeValues={":number": number},
        )


def load_session(table, sid: str) -> list[dict]:
    """Return every item of a session, strongly consistent."""
    query = {"KeyConditionExpression": Key("PK").eq(session_pk(sid)), "ConsistentRead": True}
    items: list[dict] = []
    while True:
        page = table.query(**query)
        items.extend(page["Items"])
        if "LastEvaluatedKey" not in page:
            return items
        query["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def write_items(table, items: list[dict]) -> None:
    """BatchWriteItem; boto3's batch_writer resends unprocessed items."""
    with table.batch_writer() as batch:
        for item in items:
            batch.put_item(Item=item)


def replace_session(table, sid: str, items: list[dict]) -> None:
    """Put a session back to these items. META is overwritten, never missing, so open pages keep working.

    A storm may still be running. Once its hub is gone it cannot claim any more, so the second look finds the
    last claims that it made in between.
    """
    kept = {item["SK"] for item in items}
    leftovers = [{"PK": old["PK"], "SK": old["SK"]} for old in load_session(table, sid) if old["SK"] not in kept]
    with table.batch_writer() as batch:
        for key in leftovers:
            batch.delete_item(Key=key)
        for item in items:
            batch.put_item(Item=item)
    with table.batch_writer() as batch:
        for late in load_session(table, sid):
            if is_storm_place(late.get("hub_id", "")):
                batch.delete_item(Key={"PK": late["PK"], "SK": late["SK"]})
