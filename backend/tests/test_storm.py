import json
from datetime import datetime, timedelta

import pytest

from blanketrun.api.board import build_board
from blanketrun.common import store
from blanketrun.common.invariants import check
from blanketrun.common.store import get_table, load_meta, load_session
from blanketrun.common.timefmt import utc_now
from blanketrun.ledger import claims
from blanketrun.ledger.errors import Contention
from blanketrun.local.app import LocalApp
from blanketrun.storm import runner
from blanketrun.storm.runner import run_storm

SID = "abcd1234"


@pytest.fixture
def local(monkeypatch):
    """Threads need local mode: its lock makes moto safe to call concurrently."""
    monkeypatch.setenv("BLANKETRUN_LOCAL", "1")
    app = LocalApp()
    app.start()
    yield app
    app.stop()


def storm(local, sid, **body):
    response = local.request("POST", f"/sessions/{sid}/demo/storm", body=json.dumps(body))
    return response.status, json.loads(response.body)


def test_default_storm_commits_exactly_the_stock(local):
    sid = local.seed()
    status, report = storm(local, sid)
    assert status == 200
    assert (report["committed"], report["out_of_stock"], report["other"]) == (10, 35, {})
    assert (report["replays"], report["replays_ok"]) == (5, 5)
    assert report["passed"] and all(i["ok"] for i in report["invariants"]), report["invariants"]
    assert 0 < report["p50_ms"] <= report["p95_ms"]

    items = load_session(get_table(), sid)
    assert sum(i["entity_type"] == "STORM_RUN" for i in items) == 1
    simulated = [i for i in items if i["entity_type"] == "CLAIM" and i["simulated"]]
    assert len(simulated) == 10
    assert all(i["volunteer_id"].startswith("vol:sim-") for i in simulated)
    for claim in simulated:
        lease = datetime.fromisoformat(claim["lease_expires_at"]) - datetime.fromisoformat(claim["created_at"])
        assert lease == timedelta(seconds=15)


def test_a_repeated_storm_request_gets_the_first_result(local):
    """Two pages that play the story on one board both ask for its storm."""
    sid = local.seed()
    path, size = f"/sessions/{sid}/demo/storm", {"unique": 4, "stock": 2, "replays": 1}

    def ask(key, **changes):
        return local.request("POST", path, {"Idempotency-Key": key}, json.dumps({**size, **changes}))

    first, again = ask("story-1"), ask("story-1")
    assert first.status == again.status == 200
    assert json.loads(again.body) == json.loads(first.body)
    assert "X-Idempotent-Replay" not in first.headers
    assert again.headers["X-Idempotent-Replay"] == "true"
    board = build_board(sid, load_session(get_table(), sid), utc_now())
    assert sum(event["kind"] == "storm" for event in board["events"]) == 1
    assert board["tally"]["oversells_refused"]["total"] == 2

    assert json.loads(ask("story-1", stock=3).body)["code"] == "KEY_REUSED"
    assert json.loads(ask("story-2").body)["run_id"] != json.loads(first.body)["run_id"]


def test_a_storm_claim_made_during_a_reset_does_not_outlive_it(local, monkeypatch):
    sid = local.seed()
    storm(local, sid, unique=4, stock=2, replays=1)
    read, reads = store.load_session, []

    def one_claim_too_early(table, sid):
        reads.append(read(table, sid))
        late = next(item for item in reads[0] if item["entity_type"] == "CLAIM" and item["simulated"])
        # The first look misses it.
        return [item for item in reads[-1] if len(reads) > 1 or item["SK"] != late["SK"]]

    monkeypatch.setattr(store, "load_session", one_claim_too_early)
    assert local.request("POST", f"/sessions/{sid}/demo/reset").status == 200
    items = read(get_table(), sid)
    assert [item["SK"] for item in items if item["entity_type"] == "CLAIM"] == ["CLAIM#seed-maya"]
    assert all(result["ok"] for result in check(items))


def test_board_shows_only_the_latest_storm(local):
    sid = local.seed()
    storm(local, sid, unique=4, stock=2, replays=1)
    _, latest = storm(local, sid, unique=4, stock=3, replays=1)
    board = build_board(sid, load_session(get_table(), sid), utc_now())
    place = f"storm-{latest['run_id']}"
    assert [h["hub_id"] for h in board["hubs"]] == ["alpha", place]
    assert {s["hub_id"] for s in board["stock"]} == {"alpha", place}
    assert sum(c["simulated"] for c in board["claims"]) == 3
    assert len(board["shelters"]) == 4


def test_more_stock_than_volunteers(local):
    _, report = storm(local, local.seed(), unique=3, stock=5, replays=5)
    assert (report["committed"], report["out_of_stock"], report["replays_ok"]) == (3, 0, 3)
    assert report["passed"], report["invariants"]


def test_storm_input_is_checked(local):
    sid = local.seed()
    assert storm(local, sid, unique=65)[0] == 400
    assert storm(local, sid, stock=0)[0] == 400
    assert storm(local, "nope0000")[0] == 404


def test_storm_reports_failure_when_replays_are_not_idempotent(session, monkeypatch):
    """The report must be able to fail. One volunteer, so no threads race on plain moto."""
    original = runner.commit_claim
    monkeypatch.setattr(runner, "commit_claim", lambda cmd: original({**cmd, "idem_key": runner.uuid.uuid4().hex}))
    report = run_storm(load_meta(SID), SID, unique=1, replays=1, stock=2)
    assert report["passed"] is False
    assert report["replays_ok"] == 0


def test_storm_retries_contention_like_a_client(session, monkeypatch):
    original, calls = claims.commit_claim, []

    def contended_once(cmd):
        calls.append(cmd["idem_key"])
        if len(calls) == 1:
            raise Contention(conflicts=8)
        return original(cmd)

    monkeypatch.setattr(runner, "commit_claim", contended_once)
    monkeypatch.setattr(runner, "CLIENT_RETRY_DELAY_S", 0)
    report = run_storm(load_meta(SID), SID, unique=1, replays=0, stock=1)
    assert calls[0] == calls[1]
    assert (report["committed"], report["conflict_retries"]) == (1, 8)
    assert report["passed"], report["invariants"]


def test_storm_hub_route_gives_a_target_for_claims_over_http(local):
    sid = local.seed()
    response = local.request("POST", f"/sessions/{sid}/demo/storm-hub")
    hub = json.loads(response.body)
    assert (response.status, hub["stock"]) == (201, 10)
    assert hub["hub_id"] == hub["shelter_id"] == f"storm-{hub['run_id']}"

    body = {name: hub[name] for name in ("hub_id", "shelter_id", "sku")}
    headers = {"X-Actor": "vol:sim-01", "Idempotency-Key": "k1"}
    response = local.request("POST", f"/sessions/{sid}/claims", headers, json.dumps({**body, "qty": 10}))
    assert response.status == 201
    assert json.loads(response.body)["claim"]["simulated"] is True
    headers["Idempotency-Key"] = "k2"
    response = local.request("POST", f"/sessions/{sid}/claims", headers, json.dumps({**body, "qty": 1}))
    assert json.loads(response.body)["code"] == "OUT_OF_STOCK"
