import pytest

from blanketrun.common.invariants import check
from blanketrun.common.store import get_table
from blanketrun.ledger import needs
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.errors import Contention, StaleVersion, UnknownItem
from blanketrun.ledger.needs import set_need

SID, SKU = "abcd1234", "BLANKET_WOOL"


def claim_for(shelter_id, key):
    body = {"hub_id": "alpha", "shelter_id": shelter_id, "sku": SKU, "qty": 1}
    common = {"sid": SID, "actor": "vol:sana", "pickup_lease_s": 60, "ttl": 1, "simulated": False}
    commit_claim({**common, "idem_key": key, "body": body})


def assert_invariants(items):
    assert all(result["ok"] for result in check(list(items.values())))


@pytest.fixture
def before_write(monkeypatch):
    """Run an action between the read and the write, on each attempt."""

    def install(action):
        real, attempts = needs.transact, []

        def racing(items):
            attempts.append(1)
            action(len(attempts))
            return real(items)

        monkeypatch.setattr(needs, "transact", racing)
        return attempts

    return install


def test_need_met_mid_route_becomes_surplus(session):
    result = set_need(SID, "a", SKU, requested_qty=0)
    assert result["surplus_qty"] == 15
    items = session()
    need = items["NEED#a#BLANKET_WOOL"]
    assert (need["requested_qty"], need["pledged_qty"], need["open_qty"], need["version"]) == (0, 15, -15, 2)
    assert_invariants(items)


def test_raising_a_need_has_no_surplus_and_refreshes_the_shelter(session):
    stale = session()["SHELTER#d"]["need_updated_at"]
    result = set_need(SID, "d", SKU, requested_qty=7, severity="CRITICAL")
    assert (result["surplus_qty"], result["need"]["open_qty"]) == (0, 7)
    shelter = session()["SHELTER#d"]
    assert shelter["severity"] == "CRITICAL"
    assert shelter["need_updated_at"] == result["need"]["updated_at"] > stale


def test_stale_version_reports_live_numbers_and_writes_nothing(session):
    set_need(SID, "a", SKU, requested_qty=30, expected_version=1)
    before = session()
    with pytest.raises(StaleVersion) as refused:
        set_need(SID, "a", SKU, requested_qty=0, expected_version=1)
    assert refused.value.live["version"] == 2
    assert refused.value.live["requested_qty"] == 30
    assert session() == before


def test_a_claim_in_between_is_not_lost(session, before_write):
    attempts = before_write(lambda n: claim_for("a", "race") if n == 1 else None)
    result = set_need(SID, "a", SKU, requested_qty=18, expected_version=1)
    assert len(attempts) == 2
    assert (result["need"]["pledged_qty"], result["need"]["open_qty"]) == (16, 2)
    assert_invariants(session())


def test_another_desk_in_between_is_stale_if_the_client_named_a_version(session, before_write):
    def other_desk(attempt):
        get_table().update_item(
            Key={"PK": f"SESS#{SID}", "SK": f"NEED#a#{SKU}"},
            UpdateExpression="SET version = version + :one",
            ExpressionAttributeValues={":one": 1},
        )

    before_write(other_desk)
    with pytest.raises(StaleVersion):
        set_need(SID, "a", SKU, requested_qty=18, expected_version=1)


def test_gives_up_after_five_retries(session, before_write):
    attempts = before_write(lambda n: claim_for("b", f"race-{n}"))
    with pytest.raises(Contention):
        set_need(SID, "b", SKU, requested_qty=50)
    assert len(attempts) == 1 + 5
    assert session()["NEED#b#BLANKET_WOOL"]["requested_qty"] == 25
    assert_invariants(session())


@pytest.mark.parametrize(("shelter_id", "sku"), [("nowhere", SKU), ("a", "JACKET_CHILD")])
def test_unknown_need(session, shelter_id, sku):
    with pytest.raises(UnknownItem):
        set_need(SID, shelter_id, sku, requested_qty=1)
