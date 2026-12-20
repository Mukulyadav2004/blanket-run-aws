import json
import re
from datetime import datetime
from types import SimpleNamespace

import pytest

from blanketrun.api import handler as api_handler
from blanketrun.api.handler import handler
from blanketrun.common.store import get_table
from blanketrun.ledger.errors import Contention
from blanketrun.reroute.reconciler import reconcile

CONTEXT = SimpleNamespace(
    function_name="ApiFn",
    get_remaining_time_in_millis=lambda: 15_000,
    memory_limit_in_mb=512,
    invoked_function_arn="arn:aws:lambda:ap-southeast-2:123456789012:function:ApiFn",
    aws_request_id="test-request",
)


pytestmark = pytest.mark.usefixtures("tables")


def call(method, path, body=None, headers=None):
    status, response_body, _ = call_with_headers(method, path, body, headers)
    return status, response_body


def call_with_headers(method, path, body=None, headers=None):
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"content-type": "application/json", "x-actor": "vol:maya", **(headers or {})},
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
    return response["statusCode"], json.loads(response["body"]), response["headers"]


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


def test_unexpected_errors_use_the_error_shape():
    get_table().delete()
    status, error = call("GET", "/sessions/abcd1234/board")
    assert status == 500
    assert error["code"] == "INTERNAL"


def claim(qty=5, shelter_id="b", key="k1", **changes):
    body = {"hub_id": "alpha", "shelter_id": shelter_id, "sku": "BLANKET_WOOL", "qty": qty, **changes}
    headers = {"idempotency-key": key} if key else {}
    return call_with_headers("POST", "/sessions/abcd1234/claims", json.dumps(body), headers)


def test_claim_then_replay(session):
    status, created, headers = claim()
    assert status == 201
    assert created["claim"]["status"] == "CLAIMED"
    assert created["claim"]["volunteer_id"] == "vol:maya"
    assert created["lease_expires_at"] == created["claim"]["lease_expires_at"]
    assert "X-Idempotent-Replay" not in headers

    status, replayed, headers = claim()
    assert (status, replayed) == (201, created)
    assert headers["X-Idempotent-Replay"] == "true"
    assert session()["STOCK#alpha#BLANKET_WOOL"]["reserved_qty"] == 5


def test_claim_refusals(session):
    assert claim(qty=26)[:2] == (
        409,
        {"code": "OUT_OF_STOCK", "message": "The hub does not have enough stock left.", "live": {"available_qty": 25}},
    )
    status, error, _ = claim(qty=6, shelter_id="a")
    assert (status, error["code"], error["live"]) == (409, "NEED_FILLED", {"open_qty": 5})
    status, error, _ = claim(hub_id="nowhere")
    assert (status, error["code"]) == (404, "UNKNOWN_ITEM")
    status, error, _ = claim(key=None)
    assert (status, error["code"]) == (400, "KEY_REQUIRED")
    claim()
    status, error, _ = claim(qty=4)
    assert (status, error["code"]) == (422, "KEY_REUSED")


def test_contention_tells_the_client_when_to_retry(session, monkeypatch):
    def contended(_):
        raise Contention()

    monkeypatch.setattr("blanketrun.api.handler.commit_claim", contended)
    status, error, _ = claim()
    assert (status, error["code"], error["retry_after_ms"]) == (503, "CONTENTION", 250)


@pytest.mark.parametrize("qty", [0, -5, 1.5, "5", True, None])
def test_claim_quantity_must_be_a_positive_whole_number(session, qty):
    status, error, _ = claim(qty=qty)
    assert (status, error["code"]) == (400, "INVALID_BODY")


def test_claim_needs_a_volunteer_and_a_session(session):
    body = '{"hub_id":"alpha","shelter_id":"b","sku":"BLANKET_WOOL","qty":1}'
    status, error = call("POST", "/sessions/abcd1234/claims", body, {"x-actor": "desk:shelter-a"})
    assert (status, error["code"]) == (400, "ACTOR_REQUIRED")
    status, error = call("POST", "/sessions/nope0000/claims", body, {"idempotency-key": "k"})
    assert (status, error["code"]) == (404, "SESSION_NOT_FOUND")


def test_pickup_and_deliver_routes(session):
    claim_path = f"/sessions/abcd1234/claims/{claim()[1]['claim']['claim_id']}"
    status, error = call("POST", f"{claim_path}/deliver")
    assert (status, error["code"], error["live"]) == (409, "BAD_STATE", {"status": "CLAIMED"})

    status, body = call("POST", f"{claim_path}/pickup")
    assert (status, body["claim"]["status"]) == (200, "PICKED_UP")
    assert body["delivery_due_at"] == body["claim"]["delivery_due_at"]

    status, body = call("POST", f"{claim_path}/deliver")
    assert (status, body["claim"]["status"]) == (200, "DELIVERED")

    status, error = call("POST", "/sessions/abcd1234/claims/nope/pickup")
    assert (status, error["code"]) == (404, "CLAIM_NOT_FOUND")


def test_update_need_route(session):
    path = "/sessions/abcd1234/shelters/a/needs/BLANKET_WOOL"
    status, body = call("PUT", path, '{"requested_qty":0,"expected_version":1}')
    assert (status, body["surplus_qty"], body["need"]["version"]) == (200, 15, 2)

    status, error = call("PUT", path, '{"requested_qty":5,"expected_version":1}')
    assert (status, error["code"], error["live"]["version"]) == (409, "STALE_VERSION", 2)

    for bad in ("{}", '{"requested_qty":-1}', '{"requested_qty":1,"severity":"BAD"}'):
        status, error = call("PUT", path, bad)
        assert (status, error["code"]) == (400, "INVALID_BODY")
    assert call("PUT", "/sessions/nope0000/shelters/a/needs/BLANKET_WOOL", '{"requested_qty":1}')[0] == 404


def test_ai_toggle_is_per_session(session):
    assert call("PUT", "/sessions/abcd1234/demo/ai", '{"enabled":false}') == (200, {"ai_enabled": False})
    assert call("GET", "/sessions/abcd1234/board")[1]["ai_enabled"] is False
    assert call("PUT", "/sessions/abcd1234/demo/ai", '{"enabled":"no"}')[0] == 400
    assert call("PUT", "/sessions/nope0000/demo/ai", '{"enabled":true}')[0] == 404


def test_cold_wave_toggle_is_per_session(session):
    assert call("PUT", "/sessions/abcd1234/demo/cold-wave", '{"enabled":true}') == (200, {"cold_wave": True})
    weather = call("GET", "/sessions/abcd1234/board")[1]["weather"]
    assert (weather["code_frost"], weather["simulated"]) == (True, True)
    assert call("PUT", "/sessions/abcd1234/demo/cold-wave", '{"enabled":1}')[0] == 400
    assert call("PUT", "/sessions/nope0000/demo/cold-wave", '{"enabled":true}')[0] == 404


def test_only_the_claims_volunteer_may_act_on_it(session):
    call("PUT", "/sessions/abcd1234/shelters/a/needs/BLANKET_WOOL", '{"requested_qty":0}')
    [reroute_id] = reconcile("abcd1234", "a", "BLANKET_WOOL")
    claim_id = claim()[1]["claim"]["claim_id"]
    before = session()
    for path in (
        f"claims/{claim_id}/pickup",
        "claims/seed-maya/deliver",
        f"reroutes/{reroute_id}/accept",
        f"reroutes/{reroute_id}/decline",
    ):
        for actor in ("vol:arjun", ""):
            status, error = call("POST", f"/sessions/abcd1234/{path}", headers={"x-actor": actor})
            assert (status, error["code"]) == (403, "NOT_YOUR_CLAIM")
    assert session() == before
    assert call("POST", f"/sessions/abcd1234/reroutes/{reroute_id}/accept")[0] == 200


def test_a_reset_starts_a_new_round_once_per_key(session):
    def round_id():
        return call("GET", "/sessions/abcd1234/board")[1]["round_id"]

    def reset(key=None):
        path, headers = "/sessions/abcd1234/demo/reset", {"idempotency-key": key} if key else {}
        assert call("POST", path, headers=headers) == (200, {"sid": "abcd1234"})
        return round_id()

    first = round_id()
    second = reset("k1")
    assert second != first
    claim()
    assert reset("k1") == second  # a repeated request leaves the new round alone
    assert len(call("GET", "/sessions/abcd1234/board")[1]["claims"]) == 2
    assert len({first, second, reset("k2"), reset(), reset()}) == 5


def test_only_the_storys_claim_has_a_short_pickup_time(session):
    def lease_s(key, **extra):
        status, created, _ = claim(key=key, **extra)
        assert status == 201
        start, end = (datetime.fromisoformat(created["claim"][name]) for name in ("created_at", "lease_expires_at"))
        return (end - start).total_seconds()

    assert lease_s("k1", story=True) == 20
    assert lease_s("k2") == lease_s("k3", story="yes") == 60


def test_the_board_carries_the_ledger_checks(session):
    claim(qty=5)
    safety = call("GET", "/sessions/abcd1234/board")[1]["safety"]
    assert [(c["invariant"], c["ok"]) for c in safety["checks"]] == [(1, True), (2, True), (3, True), (4, True)]
    blankets = next(line for line in safety["balance"] if line["sku"] == "BLANKET_WOOL")
    assert blankets == {"sku": "BLANKET_WOOL", "started": 40, "available": 20, "claimed": 20, "delivered": 0}
    assert (safety["lost"], safety["double_claims"]) == (0, 0)


@pytest.mark.parametrize(("bad_reads", "lost"), [(1, 0), (2, 0), (3, 4)])
def test_the_board_looks_again_before_it_says_that_stock_is_lost(session, monkeypatch, bad_reads, lost):
    read, reads = api_handler.load_session, []

    def half_a_transaction(table, sid):
        items = read(table, sid)
        reads.append(sid)
        if len(reads) <= bad_reads:
            next(i for i in items if i["SK"] == "STOCK#alpha#BLANKET_WOOL")["available_qty"] -= 4
        return items

    monkeypatch.setattr(api_handler, "load_session", half_a_transaction)
    assert call("GET", "/sessions/abcd1234/board")[1]["safety"]["lost"] == lost
    assert len(reads) == min(bad_reads + 1, 3)


def test_999_blankets_are_refused_and_nothing_moves(session):
    before = session()
    status, error, _ = claim(qty=999, simulated=True)
    assert (status, error["code"], error["live"]) == (409, "OUT_OF_STOCK", {"available_qty": 25})
    after = session()
    assert after.pop("META")["refused_simulated"] == 1
    before.pop("META")
    assert after == before


def test_nobody_answers_for_another_volunteer(session):
    call("PUT", "/sessions/abcd1234/shelters/a/needs/BLANKET_WOOL", '{"requested_qty":0}')
    [reroute_id] = reconcile("abcd1234", "a", "BLANKET_WOOL")
    before = session()
    path = f"/sessions/abcd1234/reroutes/{reroute_id}/accept"
    status, error = call("POST", path, headers={"x-actor": "vol:arjun"})
    assert (status, error["code"]) == (403, "NOT_YOUR_CLAIM")
    assert session() == before
