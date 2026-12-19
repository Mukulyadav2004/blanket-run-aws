"""The event log, the tally, the reset route and the simulated triggers of the judge console."""

import json
from datetime import timedelta

import pytest

from blanketrun.api.board import _last_activity, build_board
from blanketrun.api.events import _without_repeats
from blanketrun.common.invariants import check
from blanketrun.common.store import get_table, load_session
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.leases import expire_pickup, mark_overdue
from blanketrun.local.app import LocalApp
from blanketrun.reroute.reconciler import reconcile

SKU = "BLANKET_WOOL"


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setenv("BLANKETRUN_LOCAL", "1")
    app = LocalApp()
    app.start()
    yield app
    app.stop()


@pytest.fixture
def sid(local):
    return local.seed()


def call(local, method, path, body=None, actor="judge", **headers):
    response = local.request(method, path, {"X-Actor": actor, **headers}, json.dumps(body or {}))
    return response.status, json.loads(response.body)


def log(local, sid):
    return call(local, "GET", f"/sessions/{sid}/board")[1]["events"]


def claim(local, sid, qty=5, shelter="b", actor="vol:rohit", **extra):
    body = {"hub_id": "alpha", "shelter_id": shelter, "sku": SKU, "qty": qty, **extra}
    status, answer = call(local, "POST", f"/sessions/{sid}/claims", body, actor, **{"Idempotency-Key": f"{actor}{qty}"})
    assert status == 201
    return answer["claim"]


def test_a_fresh_session_tells_how_it_started(local, sid):
    [event] = log(local, sid)
    assert event["text"] == "Maya picked up 15 blankets for Shivajinagar Night Shelter"
    assert (event["kind"], event["simulated"]) == ("pickup", False)


def test_an_abandoned_pickup_is_told_in_one_sentence_and_marked_as_simulated(local, sid):
    made = claim(local, sid, simulated=True)
    assert made["simulated"] is True
    expire_pickup(sid, made["claim_id"])
    assert {event["text"] for event in log(local, sid) if event["simulated"]} == {
        "Rohit claimed 5 blankets for Swargate Bus Stand Shelter",
        "Rohit’s pickup expired — 5 blankets back on the board",
    }


def test_claims_are_real_unless_they_say_otherwise(local, sid):
    assert claim(local, sid)["simulated"] is False
    assert claim(local, sid, qty=1, simulated="yes")["simulated"] is False


def test_van_then_reroute_reads_as_a_story(local, sid):
    path = f"/sessions/{sid}/shelters/a/needs/{SKU}"
    assert call(local, "PUT", path, {"requested_qty": 0, "cause": "ufo"})[0] == 400
    assert call(local, "PUT", path, {"requested_qty": 0, "cause": "municipal_van"})[1]["surplus_qty"] == 15
    reconcile(sid, "a", SKU)
    [proposal] = call(local, "GET", f"/sessions/{sid}/board")[1]["reroutes"]
    assert call(local, "POST", f"/sessions/{sid}/reroutes/{proposal['reroute_id']}/accept", actor="vol:maya")[0] == 200
    call(local, "POST", f"/sessions/{sid}/claims/seed-maya/deliver", actor="vol:maya")

    events = log(local, sid)
    assert {event["text"] for event in events} == {
        "Maya picked up 15 blankets for Shivajinagar Night Shelter",
        "Municipal van arrived at Shivajinagar Night Shelter. It needs no more blankets",
        "Shivajinagar Night Shelter has enough, so Maya was asked to take 15 blankets to Swargate Bus Stand Shelter",
        "Maya said yes. 15 blankets now going to Swargate Bus Stand Shelter",
        "Maya delivered 15 blankets to Swargate Bus Stand Shelter",
    }
    assert [event["text"] for event in events if event["simulated"]] == [
        "Municipal van arrived at Shivajinagar Night Shelter. It needs no more blankets"
    ]
    assert [event["at"] for event in events] == sorted((event["at"] for event in events), reverse=True)


@pytest.mark.parametrize(
    ("edit", "text"),
    [
        ({"requested_qty": 12}, "Hadapsar Community Hall changed its need from 10 to 12 blankets"),
        ({"requested_qty": 10}, "Hadapsar Community Hall checked its numbers. They are still right"),
        ({"requested_qty": 10, "severity": "CRITICAL"}, "Hadapsar Community Hall is now critical"),
        ({"requested_qty": 10, "severity": "NORMAL"}, "Hadapsar Community Hall is no longer critical"),
    ],
)
def test_desk_edits_are_told(local, sid, edit, text):
    call(local, "PUT", f"/sessions/{sid}/shelters/c/needs/{SKU}", edit, actor="desk:c")
    assert text in [event["text"] for event in log(local, sid)]


def test_a_storm_is_one_line_and_its_expired_claims_are_another(local, sid):
    _, report = call(local, "POST", f"/sessions/{sid}/demo/storm", {"unique": 4, "stock": 2, "replays": 1})
    board = call(local, "GET", f"/sessions/{sid}/board")[1]
    assert board["storm"]["run_id"] == report["run_id"]
    assert board["storm"]["invariants"] == report["invariants"]
    for made in board["claims"]:
        if made["simulated"]:
            expire_pickup(sid, made["claim_id"])
    texts = [event["text"] for event in log(local, sid) if event["simulated"]]
    assert sorted(texts) == [
        "4 volunteers reached for 2 blankets at once. 2 got one, 2 were told there was nothing left",
        "Nobody picked up the storm’s blankets — 2 blankets back at the storm hub",
    ]


def test_reset_puts_the_same_session_back_to_the_start(local, sid):
    claim(local, sid)
    call(local, "PUT", f"/sessions/{sid}/shelters/a/needs/{SKU}", {"requested_qty": 0})
    call(local, "POST", f"/sessions/{sid}/demo/storm", {"unique": 2, "stock": 1, "replays": 0})
    call(local, "PUT", f"/sessions/{sid}/demo/ai", {"enabled": False})
    call(local, "PUT", f"/sessions/{sid}/demo/cold-wave", {"enabled": True})

    assert call(local, "POST", f"/sessions/{sid}/demo/reset") == (200, {"sid": sid})
    items = load_session(get_table(), sid)
    assert all(result["ok"] for result in check(items))
    board = call(local, "GET", f"/sessions/{sid}/board")[1]
    assert [c["claim_id"] for c in board["claims"]] == ["seed-maya"]
    assert (board["storm"], board["ai_enabled"], len(board["events"]), len(board["hubs"])) == (None, True, 1, 1)
    assert board["weather"]["simulated"] is False
    assert {row["version"] for row in board["needs"]} == {1}


def test_reset_of_an_unknown_session_is_404(local):
    assert call(local, "POST", "/sessions/nope0000/demo/reset")[0] == 404


def tally(local, sid):
    return call(local, "GET", f"/sessions/{sid}/board")[1]["tally"]


def test_tally_starts_at_zero(local, sid):
    zero = {"total": 0, "simulated": 0}
    assert tally(local, sid) == {
        name: zero for name in ("delivered", "oversells_refused", "returned", "redirected")
    }


def test_tally_counts_what_happened_and_says_what_was_simulated(local, sid):
    call(local, "POST", f"/sessions/{sid}/demo/storm", {"unique": 5, "stock": 2, "replays": 1})
    body = {"hub_id": "alpha", "shelter_id": "b", "sku": SKU, "qty": 26}  # one more than there are
    for key in ("k1", "k2"):
        headers = {"Idempotency-Key": key}
        status, answer = call(local, "POST", f"/sessions/{sid}/claims", body, "vol:sana", **headers)
        assert (status, answer["code"]) == (409, "OUT_OF_STOCK")
    expire_pickup(sid, claim(local, sid, qty=5, simulated=True)["claim_id"])
    expire_pickup(sid, claim(local, sid, qty=2, actor="vol:sana")["claim_id"])
    call(local, "PUT", f"/sessions/{sid}/shelters/a/needs/{SKU}", {"requested_qty": 0})
    reconcile(sid, "a", SKU)
    [proposal] = call(local, "GET", f"/sessions/{sid}/board")[1]["reroutes"]
    call(local, "POST", f"/sessions/{sid}/reroutes/{proposal['reroute_id']}/accept", actor="vol:maya")
    call(local, "POST", f"/sessions/{sid}/claims/seed-maya/deliver", actor="vol:maya")

    assert tally(local, sid) == {
        "delivered": {"total": 15, "simulated": 0},
        "oversells_refused": {"total": 5, "simulated": 3},
        "returned": {"total": 7, "simulated": 5},
        "redirected": {"total": 15, "simulated": 0},
    }
    call(local, "POST", f"/sessions/{sid}/demo/reset")
    assert tally(local, sid)["oversells_refused"]["total"] == 0


def test_a_refusal_that_cannot_be_counted_is_still_a_refusal(local, sid, monkeypatch):
    def broken(*_):
        raise RuntimeError("no table")

    monkeypatch.setattr("blanketrun.api.handler.count_refused", broken)
    body = {"hub_id": "alpha", "shelter_id": "b", "sku": SKU, "qty": 26}
    status, answer = call(local, "POST", f"/sessions/{sid}/claims", body, "vol:sana", **{"Idempotency-Key": "k"})
    assert (status, answer["code"]) == (409, "OUT_OF_STOCK")


def test_the_same_line_twice_in_a_row_is_told_once():
    events = [{"id": str(n), "text": text} for n, text in enumerate(["b", "b", "a", "b"])]
    assert [event["id"] for event in _without_repeats(events)] == ["0", "2", "3"]


def test_timers_do_not_count_as_activity(session):
    """Maya's seeded delivery turns late after six hours. An abandoned board must still look abandoned."""
    then = utc_now()
    later = then + timedelta(hours=7)

    def last_activity():
        return build_board("abcd1234", list(session().values()), later)["last_activity_at"]

    created = last_activity()
    assert created == session()["META"]["created_at"]
    assert mark_overdue("abcd1234", "seed-maya")["status"] == "OVERDUE"
    assert last_activity() == created
    edited = {"entity_type": "AUDIT", "action": "NEED_SET", "at": iso(later)}
    assert _last_activity([*session().values(), edited]) == iso(later)
