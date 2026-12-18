"""DynamoDB access for session partitions."""

import os
from functools import lru_cache

import boto3
from boto3.dynamodb.conditions import Key


def session_pk(sid: str) -> str:
    return f"SESS#{sid}"


@lru_cache(maxsize=1)
def get_table():
    return boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])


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
