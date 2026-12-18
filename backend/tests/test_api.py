import json
import re
from types import SimpleNamespace

import boto3
import pytest
from moto import mock_aws

from blanketrun.api.handler import handler
from blanketrun.common.store import get_table

CONTEXT = SimpleNamespace(
    function_name="ApiFn",
    memory_limit_in_mb=512,
    invoked_function_arn="arn:aws:lambda:ap-south-1:123456789012:function:ApiFn",
    aws_request_id="test-request",
)


@pytest.fixture(autouse=True)
def table():
    with mock_aws():
        get_table.cache_clear()
        yield boto3.resource("dynamodb").create_table(
            TableName="BlanketRunTable",
            KeySchema=[
                {"AttributeName": "PK", "KeyType": "HASH"},
                {"AttributeName": "SK", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "PK", "AttributeType": "S"},
                {"AttributeName": "SK", "AttributeType": "S"},
            ],
            BillingMode="PAY_PER_REQUEST",
        )
        get_table.cache_clear()


def call(method, path, body=None):
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"content-type": "application/json", "x-actor": "vol:maya"},
        "requestContext": {
            "requestId": "test-request",
            "stage": "$default",
            "http": {"method": method, "path": path},
        },
        "isBase64Encoded": False,
    }
    if body is not None:
        event["body"] = body
    response = handler(event, CONTEXT)
    return response["statusCode"], json.loads(response["body"])


@pytest.mark.parametrize("body", [None, '{"scenario":"pune-coldwave"}'])
def test_create_session_then_get_board(body):
    status, created = call("POST", "/sessions", body)
    assert status == 201
    assert re.fullmatch(r"[a-z0-9]{8}", created["sid"])

    status, board = call("GET", f"/sessions/{created['sid']}/board")
    assert status == 200
    assert board["sid"] == created["sid"]
    assert board["ai_enabled"] is True
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", board["server_time"])
    assert [v["name"] for v in board["volunteers"]] == ["Maya", "Arjun", "Sana", "Rohit", "Priya", "Kabir"]
    assert [h["hub_id"] for h in board["hubs"]] == ["alpha"]
    assert [s["shelter_id"] for s in board["shelters"]] == ["a", "b", "c", "d"]
    assert len(board["stock"]) == 2
    assert len(board["needs"]) == 5
    assert board["reroutes"] == []

    [claim] = board["claims"]
    assert claim["claim_id"] == "seed-maya"
    assert claim["volunteer_id"] == board["volunteers"][0]["id"] == "vol:maya"
    assert claim["qty"] == 15 and isinstance(claim["qty"], int)
    assert board["hubs"][0]["lat"] == 18.5167
    assert "PK" not in claim and "SK" not in claim


def test_unknown_session_is_404():
    status, body = call("GET", "/sessions/nope0000/board")
    assert status == 404
    assert body["code"] == "SESSION_NOT_FOUND"


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("{not json", "INVALID_BODY"),
        ("[]", "INVALID_BODY"),
        ('{"scenario":"atlantis"}', "UNKNOWN_SCENARIO"),
        ('{"scenario":[]}', "UNKNOWN_SCENARIO"),
    ],
)
def test_bad_create_requests_are_400(body, code):
    status, error = call("POST", "/sessions", body)
    assert status == 400
    assert error["code"] == code and error["message"]


def test_unexpected_errors_use_the_error_shape(table):
    table.delete()
    status, error = call("GET", "/sessions/abcd1234/board")
    assert status == 500
    assert error["code"] == "INTERNAL"
