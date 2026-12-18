from datetime import datetime, timezone

import pytest

from blanketrun.common.invariants import check
from blanketrun.scenarios import pune_coldwave

NOW = datetime(2026, 12, 18, 6, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def items():
    return {item["SK"]: item for item in pune_coldwave.build("abcd1234", NOW)}


def failed(items):
    return [r["invariant"] for r in check(list(items.values())) if not r["ok"]]


def test_seeded_scenario_passes_all_invariants(items):
    results = check(list(items.values()))
    assert [r["invariant"] for r in results] == [1, 2, 3, 4]
    assert all(r["ok"] for r in results), results


@pytest.mark.parametrize(
    ("sk", "field", "value", "expected"),
    [
        ("STOCK#alpha#BLANKET_WOOL", "available_qty", 24, [1]),
        ("NEED#b#BLANKET_WOOL", "open_qty", 24, [2]),
        ("CLAIM#seed-maya", "hub_id", "beta", [3]),
        ("CLAIM#seed-maya", "shelter_id", "b", [4]),
        ("CLAIM#seed-maya", "qty", 14, [3, 4]),
    ],
)
def test_breaking_one_value_fails_the_right_invariant(items, sk, field, value, expected):
    items[sk][field] = value
    assert failed(items) == expected


def test_negative_bucket_fails_even_when_the_total_matches(items):
    items["STOCK#alpha#JACKET_CHILD"].update(available_qty=-1, delivered_qty=13)
    assert failed(items) == [1]


def test_timestamps_and_ttl(items):
    ttl = int(NOW.timestamp()) + 48 * 3600
    assert {item["ttl"] for item in items.values()} == {ttl}
    assert items["META"]["created_at"] == "2026-12-18T06:00:00Z"
    assert items["SHELTER#d"]["need_updated_at"] == "2026-12-18T01:00:00Z"
    assert items["CLAIM#seed-maya"]["delivery_due_at"] == "2026-12-18T12:00:00Z"
    assert "lease_expires_at" not in items["CLAIM#seed-maya"]


def test_meta_names_its_scenario(items):
    assert items["META"]["scenario"] == "pune-coldwave"
