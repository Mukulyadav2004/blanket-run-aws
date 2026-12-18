import uuid
from datetime import datetime

import pytest
from aws_lambda_powertools.utilities.idempotency.exceptions import IdempotencyValidationError
from botocore.exceptions import ClientError

from blanketrun.common.invariants import check
from blanketrun.common.store import get_client
from blanketrun.ledger import tx
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.errors import Contention, KeyRequired, NeedFilled, OutOfStock, UnknownItem

STOCK = "STOCK#alpha#BLANKET_WOOL"


def command(qty=5, shelter_id="b", idem_key=None, **overrides):
    body = {"hub_id": "alpha", "shelter_id": shelter_id, "sku": "BLANKET_WOOL", "qty": qty}
    cmd = {"sid": "abcd1234", "actor": "vol:rohit", "pickup_lease_s": 60, "ttl": 1, "simulated": False}
    cmd["idem_key"] = idem_key or str(uuid.uuid4())
    return {**cmd, "body": {**body, **overrides}}


def assert_invariants(items):
    failures = [result for result in check(list(items.values())) if not result["ok"]]
    assert not failures


class CollidingClient:
    """Fails the first `conflicts` transactions with TransactionConflict, then uses the real client."""

    def __init__(self, conflicts):
        self.conflicts = conflicts
        self.calls = 0

    def transact_write_items(self, **kwargs):
        self.calls += 1
        if self.calls > self.conflicts:
            return get_client().transact_write_items(**kwargs)
        raise ClientError(
            {
                "Error": {"Code": "TransactionCanceledException", "Message": "conflict"},
                "CancellationReasons": [{"Code": "TransactionConflict"}, {"Code": "None"}, {"Code": "None"}],
            },
            "TransactWriteItems",
        )


@pytest.fixture
def collide(monkeypatch):
    def install(conflicts):
        client = CollidingClient(conflicts)
        monkeypatch.setattr(tx, "get_client", lambda: client)
        monkeypatch.setattr(tx.time, "sleep", lambda _: None)
        return client

    return install


def test_claim_moves_stock_and_need_together(session):
    result = commit_claim(command(qty=5))
    items = session()
    claim = items[f"CLAIM#{result['claim']['claim_id']}"]
    assert (claim["status"], claim["qty"], claim["volunteer_id"]) == ("CLAIMED", 5, "vol:rohit")
    lease = datetime.fromisoformat(claim["lease_expires_at"]) - datetime.fromisoformat(claim["created_at"])
    assert lease.total_seconds() == 60
    assert (items[STOCK]["available_qty"], items[STOCK]["reserved_qty"]) == (20, 5)
    need = items["NEED#b#BLANKET_WOOL"]
    assert (need["pledged_qty"], need["open_qty"], need["version"]) == (5, 20, 1)
    assert_invariants(items)


def test_out_of_stock_reports_live_quantity_and_writes_nothing(session):
    commit_claim(command(qty=20))
    before = session()
    with pytest.raises(OutOfStock) as refused:
        commit_claim(command(qty=6, shelter_id="c"))
    assert refused.value.live == {"available_qty": 5}
    assert session() == before


def test_need_filled_reports_live_quantity_and_writes_nothing(session):
    before = session()
    with pytest.raises(NeedFilled) as refused:
        commit_claim(command(qty=6, shelter_id="a"))
    assert refused.value.live == {"open_qty": 5}
    assert session() == before


@pytest.mark.parametrize("unknown", [{"hub_id": "nowhere"}, {"shelter_id": "nowhere"}])
def test_unknown_hub_or_shelter(session, unknown):
    with pytest.raises(UnknownItem):
        commit_claim(command(**unknown))


def test_conflicts_are_retried(session, collide):
    collide(conflicts=3)
    assert commit_claim(command())["retries"] == 3
    assert_invariants(session())


def test_contention_after_the_last_attempt(session, collide):
    before = session()
    client = collide(conflicts=100)
    with pytest.raises(Contention):
        commit_claim(command())
    assert client.calls == tx.MAX_ATTEMPTS == 8
    assert session() == before


def test_replay_returns_the_same_claim_and_deducts_nothing(session):
    first = commit_claim(command(idem_key="k1"))
    after_first = session()
    replay = commit_claim(command(idem_key="k1"))
    assert "replayed" not in first
    assert replay == {**first, "replayed": True}
    assert session() == after_first


def test_the_same_key_from_another_volunteer_is_a_new_claim(session):
    first = commit_claim(command(idem_key="k1"))
    second = commit_claim({**command(idem_key="k1"), "actor": "vol:sana"})
    assert first["claim"]["claim_id"] != second["claim"]["claim_id"]


def test_key_reused_for_a_different_body(session):
    commit_claim(command(qty=5, idem_key="k1"))
    with pytest.raises(IdempotencyValidationError):
        commit_claim(command(qty=6, idem_key="k1"))


def test_key_is_required(session):
    with pytest.raises(KeyRequired):
        commit_claim({**command(), "idem_key": None})


def test_a_refused_claim_can_be_retried_with_the_same_key(session, collide):
    collide(conflicts=tx.MAX_ATTEMPTS)
    with pytest.raises(Contention):
        commit_claim(command(idem_key="k1"))
    result = commit_claim(command(idem_key="k1"))
    assert "replayed" not in result
    assert_invariants(session())
