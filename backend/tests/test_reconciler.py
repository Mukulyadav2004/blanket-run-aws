from datetime import datetime, timedelta

import pytest

from blanketrun.common.invariants import check
from blanketrun.common.store import get_table, replace_session
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.deliveries import deliver
from blanketrun.ledger.needs import set_need
from blanketrun.ledger.reroutes import accept
from blanketrun.reroute import reconciler
from blanketrun.reroute.reconciler import reconcile
from blanketrun.scenarios import pune_coldwave

SID, SKU = "abcd1234", "BLANKET_WOOL"


def claim_for_a(qty, key):
    body = {"hub_id": "alpha", "shelter_id": "a", "sku": SKU, "qty": qty}
    common = {"sid": SID, "actor": "vol:sana", "pickup_lease_s": 60, "ttl": 1, "simulated": False}
    return commit_claim({**common, "idem_key": key, "body": body})["claim"]["claim_id"]


def update(sk, **fields):
    for name, value in fields.items():
        get_table().update_item(
            Key={"PK": f"SESS#{SID}", "SK": sk},
            UpdateExpression="SET #f = :v",
            ExpressionAttributeNames={"#f": name},
            ExpressionAttributeValues={":v": value},
        )


def proposals(session):
    return {sk.split("#")[1]: item for sk, item in session().items() if item["entity_type"] == "REROUTE"}


def test_need_met_proposes_swargate_for_mayas_blankets(session):
    set_need(SID, "a", SKU, 0)
    [reroute_id] = reconcile(SID, "a", SKU)
    proposal = proposals(session)[reroute_id]
    assert (proposal["claim_id"], proposal["volunteer_id"], proposal["qty"]) == ("seed-maya", "vol:maya", 15)
    assert (proposal["from_shelter"], proposal["to_shelter"], proposal["status"]) == ("a", "b", "PROPOSED")
    assert proposal["decision_source"] == "DETERMINISTIC_FALLBACK"
    assert "Swargate Bus Stand Shelter" in proposal["volunteer_message"]
    lifetime = datetime.fromisoformat(proposal["expires_at"]) - datetime.fromisoformat(proposal["created_at"])
    assert lifetime == timedelta(minutes=5)
    assert session()["CLAIM#seed-maya"]["shelter_id"] == "a"  # nothing moves before the volunteer agrees


def test_running_twice_proposes_once(session, monkeypatch):
    set_need(SID, "a", SKU, 0)
    stale_view = reconciler.load_session(get_table(), SID)
    assert len(reconcile(SID, "a", SKU)) == 1
    assert reconcile(SID, "a", SKU) == []
    # A parallel retry that read the session before the first proposal was written.
    monkeypatch.setattr(reconciler, "load_session", lambda *_: stale_view)
    assert reconcile(SID, "a", SKU) == []
    assert len(proposals(session)) == 1


def test_a_rerouted_claim_can_be_rerouted_again(session):
    """A to B, and then B has enough as well. Both needs are at the same version when their surplus appears."""
    set_need(SID, "a", SKU, 0)
    [first] = reconcile(SID, "a", SKU)
    accept(SID, first)
    update(f"NEED#c#{SKU}", requested_qty=15, open_qty=15)
    set_need(SID, "b", SKU, 0)
    assert session()[f"NEED#a#{SKU}"]["version"] == session()[f"NEED#b#{SKU}"]["version"]

    [second] = reconcile(SID, "b", SKU)
    proposal = proposals(session)[second]
    assert second != first
    assert (proposal["claim_id"], proposal["from_shelter"], proposal["to_shelter"]) == ("seed-maya", "b", "c")
    assert accept(SID, second)["claim"]["shelter_id"] == "c"
    assert all(result["ok"] for result in check(list(session().values())))


def test_superseded_proposals_of_a_shelter_the_claim_left_do_not_count(session):
    set_need(SID, "a", SKU, 0)
    [first] = reconcile(SID, "a", SKU)
    now = utc_now()
    view = reconciler._Session(reconciler.load_session(get_table(), SID), SKU, now)
    view.reroutes[0]["status"] = "SUPERSEDED"
    claim = {"claim_id": "seed-maya", "shelter_id": "a"}
    assert view.superseded(claim, 2) == 1
    assert view.superseded({**claim, "shelter_id": "b"}, 2) == 0


def test_two_reconciles_at_once_leave_one_live_proposal(session, monkeypatch):
    """The desk edits again while the first run still waits for the model, and the second run overtakes it."""
    plan, second = reconciler.plan_reroute, []

    def slow_plan(*args, **kwargs):
        monkeypatch.setattr(reconciler, "plan_reroute", plan)
        set_need(SID, "a", SKU, 0)
        second.extend(reconcile(SID, "a", SKU))
        return plan(*args, **kwargs)

    monkeypatch.setattr(reconciler, "plan_reroute", slow_plan)
    set_need(SID, "a", SKU, 0)
    assert reconcile(SID, "a", SKU) == []
    assert [(id, p["claim_id"], p["status"]) for id, p in proposals(session).items()] == [
        (second[0], "seed-maya", "PROPOSED")
    ]


def test_a_claim_delivered_while_the_model_thinks_gets_no_proposal(session, monkeypatch):
    plan = reconciler.plan_reroute

    def slow_plan(*args, **kwargs):
        deliver(SID, "seed-maya")
        return plan(*args, **kwargs)

    monkeypatch.setattr(reconciler, "plan_reroute", slow_plan)
    set_need(SID, "a", SKU, 0)
    assert reconcile(SID, "a", SKU) == []
    assert proposals(session) == {}


def test_a_board_started_over_while_the_model_thinks_gets_no_proposal_of_the_old_round(session, monkeypatch):
    plan = reconciler.plan_reroute

    def slow_plan(*args, **kwargs):
        replace_session(get_table(), SID, pune_coldwave.build(SID, utc_now() + timedelta(minutes=1)))
        return plan(*args, **kwargs)

    monkeypatch.setattr(reconciler, "plan_reroute", slow_plan)
    set_need(SID, "a", "BLANKET_WOOL", 0)
    assert reconcile(SID, "a", "BLANKET_WOOL") == []
    assert not [sk for sk in session() if sk.startswith("REROUTE#")]
    assert "latest_proposal" not in session()["CLAIM#seed-maya"]


def test_no_surplus_no_proposal(session):
    assert reconcile(SID, "a", SKU) == []
    assert reconcile(SID, "nowhere", SKU) == []
    assert proposals(session) == {}


@pytest.mark.parametrize("status", ["CLAIMED", "PICKED_UP", "OVERDUE"])
def test_every_claim_in_flight_can_be_rerouted(session, status):
    update("CLAIM#seed-maya", status=status)
    set_need(SID, "a", SKU, 0)
    assert len(reconcile(SID, "a", SKU)) == 1


def test_only_the_surplus_is_moved(session):
    small = claim_for_a(5, "small")
    set_need(SID, "a", SKU, 15)  # 20 on the way, 15 needed
    [reroute_id] = reconcile(SID, "a", SKU)
    assert proposals(session)[reroute_id]["claim_id"] == small


def test_two_proposals_do_not_rely_on_the_same_need(session):
    claim_for_a(5, "small")
    update(f"NEED#b#{SKU}", requested_qty=17, open_qty=17)
    set_need(SID, "a", SKU, 0)
    reconcile(SID, "a", SKU)
    assert {p["qty"]: p["to_shelter"] for p in proposals(session).values()} == {15: "b", 5: "c"}


def test_no_shelter_can_take_it(session):
    update(f"NEED#b#{SKU}", requested_qty=14, open_qty=14)
    set_need(SID, "a", SKU, 0)
    assert reconcile(SID, "a", SKU) == []


def test_a_superseded_proposal_is_replaced_under_a_new_id(session):
    set_need(SID, "a", SKU, 0)
    [first] = reconcile(SID, "a", SKU)
    update(f"REROUTE#{first}", status="SUPERSEDED")
    [second] = reconcile(SID, "a", SKU)
    assert second != first
    assert reconcile(SID, "a", SKU) == []


@pytest.mark.parametrize("answer", [{"status": "DECLINED"}, {"expires_at": iso(utc_now() - timedelta(minutes=1))}])
def test_a_settled_claim_is_proposed_again_only_after_another_edit(session, answer):
    set_need(SID, "a", SKU, 0)
    [first] = reconcile(SID, "a", SKU)
    update(f"REROUTE#{first}", **answer)
    assert reconcile(SID, "a", SKU) == []
    set_need(SID, "a", SKU, 0)
    assert len(reconcile(SID, "a", SKU)) == 1
