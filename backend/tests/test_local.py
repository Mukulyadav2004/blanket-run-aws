import json
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
import pytest

from blanketrun.common.timefmt import iso
from blanketrun.common.topology import MAIN_TABLE
from blanketrun.local.app import LocalApp
from blanketrun.local.invoke import invoke_async
from blanketrun.local.lease import LeaseTimers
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

    def put(sk, condition=None):
        extra = {"ConditionExpression": condition} if condition else {}
        item = {"PK": {"S": "SESS#x"}, "SK": {"S": sk}}
        client.transact_write_items(TransactItems=[{"Put": {"TableName": MAIN_TABLE.name, "Item": item, **extra}}])

    poller = StreamPoller(MAIN_TABLE.name, handler)
    put("A")
    put("B")
    poller.start()
    with pytest.raises(client.exceptions.TransactionCanceledException):
        put("A", "attribute_not_exists(PK)")
    put("LAST")
    assert done.wait(10)
    poller.stop()
    assert seen == ["A", "B", "LAST"]


def test_lease_timer_fires_at_the_deadline_once_per_name():
    fired = []
    called = threading.Event()
    timers = LeaseTimers(lambda event: (fired.append((event, datetime.now(timezone.utc))), called.set()))
    deadline = iso(datetime.now(timezone.utc) + timedelta(seconds=2))
    assert timers.schedule("s-c1", deadline, {"claim_id": "c1"}) is True
    assert timers.schedule("s-c1", deadline, {"claim_id": "again"}) is False
    assert called.wait(10)
    timers.stop()
    [(event, at)] = fired
    assert event == {"claim_id": "c1"}
    assert at >= datetime.fromisoformat(deadline)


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
