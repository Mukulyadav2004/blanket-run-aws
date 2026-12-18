"""DynamoDB access for session partitions."""

import os
from functools import lru_cache

import boto3
from boto3.dynamodb.conditions import Key
from boto3.dynamodb.types import TypeSerializer
from botocore.config import Config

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


def load_meta(sid: str) -> dict | None:
    key = {"PK": session_pk(sid), "SK": "META"}
    return get_table().get_item(Key=key, ConsistentRead=True).get("Item")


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
