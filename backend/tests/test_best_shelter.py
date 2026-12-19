from datetime import UTC, datetime, timedelta

import pytest

from blanketrun.api.best_shelter import NOT_RANKED
from blanketrun.api.board import build_board
from blanketrun.common.timefmt import iso
from blanketrun.reroute.scorer import haversine_km
from blanketrun.scenarios import pune_coldwave
from blanketrun.storm.hub import _seed as storm_rows

NOW = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)


@pytest.fixture
def items(tables):
    return {item["SK"]: item for item in pune_coldwave.build("abcd1234", NOW)}


def shelters(items):
    board = build_board("abcd1234", list(items.values()), NOW)
    return {shelter["shelter_id"]: shelter for shelter in board["shelters"]}


def ranking(found):
    return sorted((id for id, s in found.items() if s["score"] is not None), key=lambda id: -found[id]["score"])


def reasons(found):
    return {id: s["best_pick_reason"] for id, s in found.items() if s["best_pick_reason"]}


def test_swargate_is_the_best_pick_of_the_seeded_evening(items):
    found = shelters(items)
    assert ranking(found) == ["b", "a", "c"]  # critical first, then by distance
    assert reasons(found) == {"b": "Critical, worth 1.2 km more"}
    assert found["b"]["distance_km_from_hub"] == 2.9
    assert found["b"]["hub_name"] == items["HUB#alpha"]["name"]
    hub_km = haversine_km(items["HUB#alpha"], items["SHELTER#b"])
    assert found["b"]["score"] == pytest.approx(2 / (hub_km + 1))  # the scorer's own formula, for one blanket


def test_a_shelter_that_needs_nothing_is_not_ranked(items):
    yerawada = shelters(items)["d"]
    assert {name: yerawada[name] for name in NOT_RANKED} == NOT_RANKED


def test_the_closest_shelter_wins_once_the_critical_one_is_full(items):
    for sku in ("BLANKET_WOOL", "JACKET_CHILD"):
        items[f"NEED#b#{sku}"]["open_qty"] = 0
    assert reasons(shelters(items)) == {"a": "Closest to the hub"}


def test_a_critical_shelter_that_is_also_the_closest(items):
    items["SHELTER#a"]["severity"] = "CRITICAL"
    assert reasons(shelters(items)) == {"a": "Critical, closest"}


def test_a_confirmed_need_beats_a_closer_one_that_may_be_out_of_date(items):
    items["SHELTER#b"]["severity"] = "NORMAL"
    items["SHELTER#a"]["need_updated_at"] = iso(NOW - timedelta(hours=5))
    assert reasons(shelters(items)) == {"b": "Closest with a recently confirmed need"}


def test_without_blankets_only_the_shelter_that_needs_jackets_is_ranked(items):
    items["STOCK#alpha#BLANKET_WOOL"]["available_qty"] = 0
    assert ranking(shelters(items)) == ["b"]
    items["STOCK#alpha#JACKET_CHILD"]["available_qty"] = 0
    assert ranking(shelters(items)) == []


def test_a_storm_changes_nothing(items):
    before = shelters(items)
    items.update({row["SK"]: row for row in storm_rows("abcd1234", "storm-1", 50, 1)})
    assert shelters(items) == before
