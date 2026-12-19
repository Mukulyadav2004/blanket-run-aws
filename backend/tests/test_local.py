import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
import pytest

from blanketrun.common.invariants import check
from blanketrun.common.store import get_table, load_session
from blanketrun.common.timefmt import iso
from blanketrun.common.topology import MAIN_TABLE
from blanketrun.local.app import LocalApp
from blanketrun.local.invoke import invoke_async
from blanketrun.local.lease import LeaseWorkflows
from blanketrun.local.server import LocalServer
from blanketrun.local.stream import StreamPoller

PACKAGE = Path(__file__).resolve().parents[1] / "blanketrun"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("BLANKETRUN_LOCAL", "1")
    app = LocalApp()
    app.start()
    yield app
    app.stop()


@pytest.fixture
def base_url(app):
    server = LocalServer(0, app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def http(method, url, headers=None):
    request = urllib.request.Request(url, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.headers, error.read()


def test_session_and_board_over_http(base_url):
    status, _, body = http("POST", f"{base_url}/sessions")
    assert status == 201
    sid = json.loads(body)["sid"]
    assert re.fullmatch(r"[a-z0-9]{8}", sid)

    status, headers, body = http("GET", f"{base_url}/sessions/{sid}/board", {"Origin": "http://localhost:5173"})
    assert status == 200
    assert headers["access-control-allow-origin"] == "http://localhost:5173"
    assert len(json.loads(body)["shelters"]) == 4


def test_gateway_errors(base_url):
    assert http("GET", f"{base_url}/nope")[0] == 404
    status, _, body = http("GET", f"{base_url}/sessions/nope0000/board")
    assert (status, json.loads(body)["code"]) == (404, "SESSION_NOT_FOUND")


def test_local_mode_needs_the_flag(monkeypatch):
    monkeypatch.delenv("BLANKETRUN_LOCAL", raising=False)
    with pytest.raises(RuntimeError, match="BLANKETRUN_LOCAL"):
        LocalApp()


def test_stream_delivers_in_order_survives_rollbacks_and_retries_failures(app):
    """Uses its own poller, next to the app's."""
    seen, done, calls = [], threading.Event(), []

    def handler(event):
        calls.append(1)
        records = event["Records"]
        if len(calls) == 1:  # fail the second record once; the first must not come back
            seen.append(records[0]["dynamodb"]["NewImage"]["SK"]["S"])
            return {"batchItemFailures": [{"itemIdentifier": records[1]["dynamodb"]["SequenceNumber"]}]}
        for record in records:
            assert isinstance(record["dynamodb"]["ApproximateCreationDateTime"], float)
            seen.append(record["dynamodb"]["NewImage"]["SK"]["S"])
        if "LAST" in seen:
            done.set()

    client = boto3.client("dynamodb")

    def put(sk, condition=None, entity_type="HUB_STOCK"):
        extra = {"ConditionExpression": condition} if condition else {}
        item = {"PK": {"S": "SESS#x"}, "SK": {"S": sk}, "entity_type": {"S": entity_type}}
        client.transact_write_items(TransactItems=[{"Put": {"TableName": MAIN_TABLE.name, "Item": item, **extra}}])

    poller = StreamPoller(MAIN_TABLE.name, handler)
    put("A")
    put("B")
    put("IGNORED", entity_type="AUDIT")
    poller.start()
    with pytest.raises(client.exceptions.TransactionCanceledException):
        put("A", "attribute_not_exists(PK)")
    put("LAST")
    assert done.wait(10)
    poller.stop()
    assert seen == ["A", "B", "LAST"]


def test_stream_never_shows_a_write_that_was_rolled_back(app):
    """A transaction fails between the poller's two calls. Its first write must not be delivered."""
    client = boto3.client("dynamodb")

    def put(sk, **extra):
        item = {"PK": {"S": "SESS#x"}, "SK": {"S": sk}, "entity_type": {"S": "CLAIM"}}
        return {"Put": {"TableName": MAIN_TABLE.name, "Item": item, **extra}}

    def fail():
        with pytest.raises(client.exceptions.TransactionCanceledException):
            client.transact_write_items(
                TransactItems=[put("PHANTOM"), put("REAL", ConditionExpression="attribute_not_exists(PK)")]
            )

    client.transact_write_items(TransactItems=[put("REAL")])
    poller = StreamPoller(MAIN_TABLE.name, lambda event: None)
    poller.connect()
    get_records, failing = poller._client.get_records, threading.Thread(target=fail)

    def fail_first(**kwargs):
        failing.start()
        failing.join(0.5)  # it can only finish in time if the poller left a gap
        return get_records(**kwargs)

    poller._client.get_records = fail_first
    records = poller._read()
    failing.join(10)
    assert [record["dynamodb"]["NewImage"]["SK"]["S"] for record in records] == ["REAL"]


def lease_input(seconds):
    return {"sid": "s", "claim_id": "c1", "lease_expires_at": iso(datetime.now(UTC) + timedelta(seconds=seconds))}


def test_lease_workflow_waits_for_each_deadline_and_runs_once_per_name():
    calls, finished = [], threading.Event()

    def lease_fn(event):
        calls.append((event["action"], datetime.now(UTC)))
        if event["action"] == "pickup_deadline":
            return {"status": "PICKED_UP", "delivery_due_at": delivery_due_at}
        finished.set()
        return {"status": "OVERDUE"}

    workflow_input = lease_input(seconds=1)
    delivery_due_at = iso(datetime.now(UTC) + timedelta(seconds=2))
    workflows = LeaseWorkflows(lease_fn)
    assert workflows.start("s-c1", workflow_input) is True
    assert workflows.start("s-c1", workflow_input) is False
    assert finished.wait(10)
    workflows.stop()
    assert [action for action, _ in calls] == ["pickup_deadline", "delivery_deadline"]
    assert calls[0][1] >= datetime.fromisoformat(workflow_input["lease_expires_at"])
    assert calls[1][1] >= datetime.fromisoformat(delivery_due_at)


def test_lease_workflow_falls_back_to_the_failsafe():
    calls, finished = [], threading.Event()

    def lease_fn(event):
        calls.append(event)
        if event["action"] == "failsafe":
            finished.set()
            return {}
        raise RuntimeError("boom")

    workflows = LeaseWorkflows(lease_fn)
    workflows.start("s-c1", lease_input(seconds=0))
    assert finished.wait(10)
    workflows.stop()
    assert [call["action"] for call in calls] == ["pickup_deadline", "failsafe"]
    assert calls[1]["error"] == {"Error": "RuntimeError", "Cause": "boom"}


def test_claims_run_through_the_whole_lease_by_themselves(app, caplog):
    caplog.set_level(logging.INFO)
    """Stream -> router -> workflow -> LeaseFn, with one-second leases."""
    sid = app.seed()
    get_table().update_item(
        Key={"PK": f"SESS#{sid}", "SK": "META"},
        UpdateExpression="SET pickup_lease_s = :s, delivery_lease_s = :s",
        ExpressionAttributeValues={":s": 1},
    )

    def post(path, key="k", **body):
        headers = {"X-Actor": "vol:rohit", "Idempotency-Key": key}
        response = app.request("POST", f"/sessions/{sid}{path}", headers, json.dumps(body))
        assert response.status in (200, 201), response.body
        return json.loads(response.body)["claim"]["claim_id"]

    target = {"hub_id": "alpha", "shelter_id": "b", "sku": "JACKET_CHILD"}
    late = post("/claims", key="late", qty=3, **target)
    post(f"/claims/{late}/pickup")
    abandoned = post("/claims", key="abandoned", qty=2, **target)

    wanted = {late: "OVERDUE", abandoned: "EXPIRED", "seed-maya": "PICKED_UP"}
    give_up = time.monotonic() + 20
    while True:
        items = load_session(get_table(), sid)
        statuses = {i["SK"].removeprefix("CLAIM#"): i["status"] for i in items if i["entity_type"] == "CLAIM"}
        if statuses == wanted:
            break
        assert time.monotonic() < give_up, statuses
        time.sleep(0.1)
    [stock] = [i for i in items if i["SK"] == "STOCK#alpha#JACKET_CHILD"]
    assert (stock["available_qty"], stock["reserved_qty"], stock["in_transit_qty"]) == (9, 0, 3)
    assert all(result["ok"] for result in check(items))
    while "Subject: Late: 3 kids' jackets for Swargate Bus Stand Shelter" not in caplog.text:
        assert time.monotonic() < give_up, caplog.text
        time.sleep(0.1)


def test_async_invoke_returns_before_the_handler_finishes():
    release, finished = threading.Event(), threading.Event()
    thread = invoke_async(lambda event: (release.wait(10), finished.set()), {})
    assert not finished.is_set()
    release.set()
    thread.join(10)
    assert finished.is_set()


def test_production_code_does_not_know_about_local_mode():
    for path in PACKAGE.rglob("*.py"):
        if path.relative_to(PACKAGE).parts[0] != "local":
            source = path.read_text()
            assert "blanketrun.local" not in source and "BLANKETRUN_LOCAL" not in source, path


def test_need_met_leads_to_a_proposal_by_itself(app):
    sid = app.seed()
    response = app.request(
        "PUT", f"/sessions/{sid}/shelters/a/needs/BLANKET_WOOL", body=json.dumps({"requested_qty": 0})
    )
    assert response.status == 200
    give_up = time.monotonic() + 10
    while not (reroutes := json.loads(app.request("GET", f"/sessions/{sid}/board").body)["reroutes"]):
        assert time.monotonic() < give_up
        time.sleep(0.1)
    [proposal] = reroutes
    assert (proposal["claim_id"], proposal["to_shelter"], proposal["status"]) == ("seed-maya", "b", "PROPOSED")

    path = f"/sessions/{sid}/reroutes/{proposal['reroute_id']}"
    response = app.request("POST", f"{path}/accept", {"X-Actor": "vol:maya"})
    assert (response.status, json.loads(response.body)["claim"]["shelter_id"]) == (200, "b")
    response = app.request("POST", f"{path}/decline", {"X-Actor": "vol:maya"})
    assert (response.status, json.loads(response.body)["code"]) == (409, "PROPOSAL_CLOSED")
    assert app.request("POST", f"/sessions/{sid}/reroutes/nope/accept").status == 404


def test_stranded_blankets_move_once_another_shelter_needs_more(app, caplog):
    caplog.set_level(logging.INFO)
    """Maya's 15 fit nowhere, until Hadapsar raises its need from 10 to 20."""
    sid = app.seed()

    def board():
        return json.loads(app.request("GET", f"/sessions/{sid}/board").body)

    def ask_for(shelter_id, qty):
        path = f"/sessions/{sid}/shelters/{shelter_id}/needs/BLANKET_WOOL"
        assert app.request("PUT", path, body=json.dumps({"requested_qty": qty})).status == 200

    def wait_for(done):
        give_up = time.monotonic() + 10
        while not done():
            assert time.monotonic() < give_up
            time.sleep(0.1)

    ask_for("b", 0)
    ask_for("a", 0)
    wait_for(lambda: caplog.text.count("No shelter can take this claim") == 1)
    ask_for("c", 12)  # more room, but still not enough
    wait_for(lambda: caplog.text.count("No shelter can take this claim") == 2)
    assert board()["reroutes"] == []

    ask_for("c", 20)
    wait_for(lambda: board()["reroutes"])
    [proposal] = board()["reroutes"]
    assert (proposal["claim_id"], proposal["from_shelter"], proposal["to_shelter"]) == ("seed-maya", "a", "c")
    assert caplog.text.count("Subject:") == 1  # the coordinator is not told twice
