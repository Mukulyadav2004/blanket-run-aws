import pytest

from blanketrun.api.board import build_board
from blanketrun.common.invariants import check
from blanketrun.common.store import get_table
from blanketrun.common.timefmt import utc_now
from blanketrun.lease.handler import handler
from blanketrun.ledger import leases
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.deliveries import deliver, pickup
from blanketrun.ledger.errors import Contention, LeaseExpired
from blanketrun.local.app import LambdaContext

SID = "abcd1234"
STOCK, NEED = "STOCK#alpha#BLANKET_WOOL", "NEED#b#BLANKET_WOOL"


@pytest.fixture
def claim_id(session):
    body = {"hub_id": "alpha", "shelter_id": "b", "sku": "BLANKET_WOOL", "qty": 5}
    cmd = {"sid": SID, "actor": "vol:rohit", "idem_key": "k", "pickup_lease_s": 60, "ttl": 1, "simulated": False}
    return commit_claim({**cmd, "body": body})["claim"]["claim_id"]


def deadline(action, claim_id):
    return handler({"action": action, "sid": SID, "claim_id": claim_id}, LambdaContext("LeaseFn"))


def audits(items):
    return [item for item in items.values() if item["entity_type"] == "AUDIT"]


def assert_invariants(items):
    assert all(result["ok"] for result in check(list(items.values())))


def test_an_expired_claim_stays_on_the_board_next_to_the_returned_stock(session, claim_id):
    deadline("pickup_deadline", claim_id)
    board = build_board(SID, list(session().values()), utc_now())
    [claim] = [claim for claim in board["claims"] if claim["claim_id"] == claim_id]
    assert (claim["status"], claim["qty"], claim["volunteer_id"]) == ("EXPIRED", 5, "vol:rohit")
    [stock] = [row for row in board["stock"] if row["sku"] == "BLANKET_WOOL"]
    assert (stock["available_qty"], stock["reserved_qty"]) == (25, 0)


def test_missed_pickup_returns_the_stock_once(session, claim_id):
    assert deadline("pickup_deadline", claim_id) == {"status": "EXPIRED"}
    items = session()
    assert items[f"CLAIM#{claim_id}"]["status"] == "EXPIRED"
    assert (items[STOCK]["available_qty"], items[STOCK]["reserved_qty"]) == (25, 0)
    assert (items[NEED]["pledged_qty"], items[NEED]["open_qty"]) == (0, 25)
    [audit] = audits(items)
    assert (audit["action"], audit["claim_id"], audit["qty"]) == ("LEASE_EXPIRED", claim_id, 5)
    assert_invariants(items)

    assert deadline("pickup_deadline", claim_id) == {"status": "EXPIRED"}  # a retry by the workflow
    assert session() == items

    with pytest.raises(LeaseExpired):
        pickup(SID, claim_id, 120)


def test_pickup_in_time_keeps_the_stock_and_reports_the_next_deadline(session, claim_id):
    due = pickup(SID, claim_id, 120)["delivery_due_at"]
    before = session()
    assert deadline("pickup_deadline", claim_id) == {"status": "PICKED_UP", "delivery_due_at": due}
    assert session() == before


def test_pickup_wins_the_race_at_the_deadline(session, claim_id, monkeypatch):
    real = leases.transact

    def pickup_first(items):
        pickup(SID, claim_id, 120)
        return real(items)

    monkeypatch.setattr(leases, "transact", pickup_first)
    assert deadline("pickup_deadline", claim_id)["status"] == "PICKED_UP"
    items = session()
    assert items[STOCK]["in_transit_qty"] == 20
    assert audits(items) == []
    assert_invariants(items)


def test_late_delivery_is_overdue_but_never_restocked(session, claim_id):
    pickup(SID, claim_id, 120)
    before = session()
    assert deadline("delivery_deadline", claim_id) == {"status": "OVERDUE"}
    items = session()
    assert (items[STOCK], items[NEED]) == (before[STOCK], before[NEED])
    assert [audit["action"] for audit in audits(items)] == ["DELIVERY_OVERDUE"]
    assert_invariants(items)
    deliver(SID, claim_id)
    assert_invariants(session())


def test_delivered_in_time_changes_nothing(session, claim_id):
    pickup(SID, claim_id, 120)
    deliver(SID, claim_id)
    before = session()
    assert deadline("delivery_deadline", claim_id)["status"] == "DELIVERED"
    assert session() == before


def test_a_claim_that_moved_shelter_in_between_is_tried_again(session, claim_id, monkeypatch):
    real = leases.transact

    def reroute_first(items):
        get_table().update_item(
            Key={"PK": f"SESS#{SID}", "SK": f"CLAIM#{claim_id}"},
            UpdateExpression="SET shelter_id = :c",
            ExpressionAttributeValues={":c": "c"},
        )
        return real(items)

    monkeypatch.setattr(leases, "transact", reroute_first)
    with pytest.raises(Contention):
        deadline("pickup_deadline", claim_id)
    assert session()[NEED]["pledged_qty"] == 5


def test_a_claim_that_is_gone_ends_quietly(session):
    assert deadline("pickup_deadline", "nope") == {"status": "GONE"}
    assert deadline("delivery_deadline", "nope") == {"status": "GONE"}


def test_unknown_action_is_an_error(session, claim_id):
    with pytest.raises(KeyError):
        deadline("nap_time", claim_id)


def test_failsafe_leaves_an_audit_row_and_changes_nothing_else(session, claim_id):
    before = session()
    event = {"action": "failsafe", "sid": SID, "claim_id": claim_id, "error": {"Error": "Boom", "Cause": "..."}}
    handler(event, LambdaContext("LeaseFn"))
    items = session()
    [audit] = audits(items)
    assert (audit["action"], audit["error"]) == ("LEASE_FAILED", "Boom")
    assert {sk: item for sk, item in items.items() if item is not audit} == before
