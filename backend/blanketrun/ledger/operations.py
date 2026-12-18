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


def move_quantity(
    sid: str,
    sk: str,
    qty: int,
    *,
    take: str,
    give: str,
    condition: str = "attribute_exists(PK)",
    values: dict | None = None,
) -> dict:
    """Move qty between two counters of one stock or need row."""
    return {
        "Update": {
            "TableName": os.environ["TABLE_NAME"],
            "Key": to_attributes({"PK": session_pk(sid), "SK": sk}),
            "UpdateExpression": f"SET {take} = {take} - :q, {give} = {give} + :q",
            "ConditionExpression": condition,
            "ExpressionAttributeValues": to_attributes({":q": qty, **(values or {})}),
            "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
        }
    }


def update_claim(sid: str, claim_id: str, expression: str, condition: str, values: dict) -> dict:
    return update_row(sid, f"CLAIM#{claim_id}", expression, condition, values)


def update_row(sid: str, sk: str, expression: str, condition: str, values: dict) -> dict:
    """Update a row that has a status. The condition must use #status."""
    return {
        "Update": {
            "TableName": os.environ["TABLE_NAME"],
            "Key": to_attributes({"PK": session_pk(sid), "SK": sk}),
            "UpdateExpression": expression,
            "ConditionExpression": condition,
            "ExpressionAttributeNames": {"#status": "status"},
            "ExpressionAttributeValues": to_attributes(values),
        }
    }
