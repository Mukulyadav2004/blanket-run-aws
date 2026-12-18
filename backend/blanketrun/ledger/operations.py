"""Building blocks shared by the transactions that move an existing claim along."""

import os

from blanketrun.common.store import get_table, session_pk, to_attributes
from blanketrun.ledger.errors import ClaimNotFound


def read_claim(sid: str, claim_id: str) -> dict:
    """Return the stored claim, strongly consistent."""
    key = {"PK": session_pk(sid), "SK": f"CLAIM#{claim_id}"}
    item = get_table().get_item(Key=key, ConsistentRead=True).get("Item")
    if item is None:
        raise ClaimNotFound()
    return item


def stock_key(claim: dict) -> str:
    return f"STOCK#{claim['hub_id']}#{claim['sku']}"


def need_key(claim: dict) -> str:
    return f"NEED#{claim['shelter_id']}#{claim['sku']}"


def move_quantity(sid: str, sk: str, qty: int, *, take: str, give: str) -> dict:
    """Move qty between two counters of one stock or need row."""
    return {
        "Update": {
            "TableName": os.environ["TABLE_NAME"],
            "Key": to_attributes({"PK": session_pk(sid), "SK": sk}),
            "UpdateExpression": f"SET {take} = {take} - :q, {give} = {give} + :q",
            "ConditionExpression": "attribute_exists(PK)",
            "ExpressionAttributeValues": to_attributes({":q": qty}),
        }
    }


def update_claim(sid: str, claim_id: str, expression: str, condition: str, values: dict) -> dict:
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
