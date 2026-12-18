from datetime import timedelta

import pytest

from blanketrun.common import ports
from blanketrun.common.invariants import check
from blanketrun.common.store import get_table
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger import reroutes
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.deliveries import deliver
from blanketrun.ledger.errors import ProposalClosed, ProposalNotFound, SurplusGone, TargetFilled
from blanketrun.ledger.needs import set_need
from blanketrun.ledger.reroutes import accept, decline
from blanketrun.reroute.reconciler import reconcile

SID, SKU = "abcd1234", "BLANKET_WOOL"


@pytest.fixture
def reconciles(monkeypatch):
    started = []
    monkeypatch.setattr(ports, "start_reconcile", started.append)
    return started


@pytest.fixture
def proposal_id(session, reconciles):
    """Shelter A's need is met while Maya is on her way with 15 blankets."""
    set_need(SID, "a", SKU, 0)
    [reroute_id] = reconcile(SID, "a", SKU)
    return reroute_id


def claim_for(shelter_id, qty):
    body = {"hub_id": "alpha", "shelter_id": shelter_id, "sku": SKU, "qty": qty}
    common = {"sid": SID, "actor": "vol:sana", "pickup_lease_s": 60, "ttl": 1, "simulated": False}
    return commit_claim({**common, "idem_key": "rival", "body": body})["claim"]["claim_id"]


def need(items, shelter_id):
    row = items[f"NEED#{shelter_id}#{SKU}"]
    return int(row["pledged_qty"]), int(row["open_qty"])


def assert_invariants(items):
    assert all(result["ok"] for result in check(list(items.values())))


def test_accept_moves_the_pledge_from_a_to_b(session, proposal_id):
    result = accept(SID, proposal_id)
    assert (result["claim"]["shelter_id"], result["claim"]["status"]) == ("b", "PICKED_UP")
    assert (result["proposal"]["reroute_id"], result["proposal"]["status"]) == (proposal_id, "ACCEPTED")
    items = session()
    assert items["CLAIM#seed-maya"]["rerouted_from"] == "a"
    assert (need(items, "a"), need(items, "b")) == ((0, 0), (15, 10))
    assert_invariants(items)

    deliver(SID, "seed-maya")
    items = session()
    assert items[f"NEED#b#{SKU}"]["delivered_qty"] == 15
    assert_invariants(items)


def test_accepting_twice_moves_it_once(session, proposal_id):
    accept(SID, proposal_id)
    before = session()
    with pytest.raises(ProposalClosed) as refused:
        accept(SID, proposal_id)
    assert refused.value.live == {"status": "ACCEPTED"}
    assert session() == before


def test_target_filled_looks_for_another_shelter(session, proposal_id, reconciles):
    claim_for("b", 11)  # leaves 14 open at B
    with pytest.raises(TargetFilled) as refused:
        accept(SID, proposal_id)
    assert refused.value.live == {"open_qty": 14}
    items = session()
    assert items[f"REROUTE#{proposal_id}"]["status"] == "SUPERSEDED"
    assert items["CLAIM#seed-maya"]["shelter_id"] == "a"
    assert_invariants(items)
    assert reconciles == [{"sid": SID, "shelter_id": "a", "sku": SKU}]

    set_need(SID, "c", SKU, 30)
    [second] = reconcile(**reconciles[0])
    assert accept(SID, second)["claim"]["shelter_id"] == "c"
    assert_invariants(session())


def test_target_filled_is_reported_even_if_the_reconciler_cannot_start(session, proposal_id, monkeypatch):
    def broken(_):
        raise RuntimeError("throttled")

    monkeypatch.setattr(ports, "start_reconcile", broken)
    claim_for("b", 11)
    with pytest.raises(TargetFilled):
        accept(SID, proposal_id)


def test_an_expired_proposal_is_refused(session, proposal_id):
    get_table().update_item(
        Key={"PK": f"SESS#{SID}", "SK": f"REROUTE#{proposal_id}"},
        UpdateExpression="SET expires_at = :t",
        ExpressionAttributeValues={":t": iso(utc_now() - timedelta(seconds=1))},
    )
    before = session()
    for answer in (accept, decline):
        with pytest.raises(ProposalClosed) as refused:
            answer(SID, proposal_id)
        assert refused.value.live == {"status": "EXPIRED"}
    assert session() == before


def test_the_transaction_itself_refuses_a_proposal_that_expires_in_between(session, proposal_id, monkeypatch):
    later = utc_now() + timedelta(minutes=6)
    proposal = session()[f"REROUTE#{proposal_id}"]
    monkeypatch.setattr(reroutes, "_open_proposal", lambda *_: (proposal, iso(later)))
    before = session()
    with pytest.raises(ProposalClosed):
        accept(SID, proposal_id)
    assert session() == before


def test_a_claim_delivered_in_the_meantime_closes_the_proposal(session, proposal_id, reconciles):
    deliver(SID, "seed-maya")
    with pytest.raises(ProposalClosed):
        accept(SID, proposal_id)
    items = session()
    assert items[f"REROUTE#{proposal_id}"]["status"] == "SUPERSEDED"
    assert need(items, "b") == (0, 25)
    assert reconciles == [{"sid": SID, "shelter_id": "a", "sku": SKU}]
    assert reconcile(**reconciles[0]) == []  # nobody else is on the way
    assert_invariants(items)


@pytest.mark.parametrize(("requested", "live"), [(20, 5), (5, -10)])
def test_a_surplus_that_is_gone_or_too_small_keeps_the_claim(session, proposal_id, reconciles, requested, live):
    """The desk asks for blankets again while the volunteer is still deciding."""
    set_need(SID, "a", SKU, requested)
    with pytest.raises(SurplusGone) as refused:
        accept(SID, proposal_id)
    assert refused.value.live == {"open_qty": live}
    assert reconciles == [{"sid": SID, "shelter_id": "a", "sku": SKU}]
    items = session()
    assert items[f"REROUTE#{proposal_id}"]["status"] == "SUPERSEDED"
    assert items["CLAIM#seed-maya"]["shelter_id"] == "a"
    assert (need(items, "a"), need(items, "b")) == ((15, live), (0, 25))
    assert_invariants(items)


def test_decline_keeps_the_claim_where_it_was(session, proposal_id):
    assert decline(SID, proposal_id)["proposal"]["status"] == "DECLINED"
    items = session()
    assert items["CLAIM#seed-maya"]["shelter_id"] == "a"
    assert need(items, "a") == (15, -15)
    with pytest.raises(ProposalClosed):
        accept(SID, proposal_id)


def test_after_a_no_another_volunteer_is_asked(session, reconciles):
    sanas = claim_for("a", 5)
    set_need(SID, "a", SKU, 5)  # 20 on the way: Maya's 15 are the surplus
    [first] = reconcile(SID, "a", SKU)
    assert session()[f"REROUTE#{first}"]["claim_id"] == "seed-maya"
    decline(SID, first)
    assert reconciles == [{"sid": SID, "shelter_id": "a", "sku": SKU}]

    [second] = reconcile(**reconciles[0])
    assert session()[f"REROUTE#{second}"]["claim_id"] == sanas
    decline(SID, second)
    assert reconcile(**reconciles[1]) == []  # everybody was asked once


def test_a_no_counts_even_if_the_reconciler_cannot_start(session, proposal_id, monkeypatch):
    def broken(_):
        raise RuntimeError("throttled")

    monkeypatch.setattr(ports, "start_reconcile", broken)
    assert decline(SID, proposal_id)["proposal"]["status"] == "DECLINED"


def test_unknown_proposal(session):
    with pytest.raises(ProposalNotFound):
        accept(SID, "nope")
