from datetime import UTC, datetime, timedelta

import pytest

from blanketrun.common.timefmt import iso
from blanketrun.reroute.scorer import haversine_km, pick_excess, rank_options

NOW = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)
HUB = {"lat": 18.5167, "lon": 73.8411}
KM = 1 / 111.195  # degrees of latitude per km


def place(km):
    """A point this many km north of the hub."""
    return {"lat": HUB["lat"] + km * KM, "lon": HUB["lon"]}


def shelter(shelter_id, km, open_qty=20, severity="NORMAL", hours_old=0):
    updated = iso(NOW - timedelta(hours=hours_old))
    common = {"shelter_id": shelter_id, "name": shelter_id.upper(), "need_updated_at": updated}
    return {**common, **place(km), "open_qty": open_qty, "severity": severity}


def rank(*candidates, qty=10, source_km=2, **options):
    ranked = rank_options(qty=qty, hub=HUB, source=place(source_km), candidates=list(candidates), now=NOW, **options)
    return {option.shelter_id: option for option in ranked}


def test_distance_between_the_hub_and_swargate():
    assert haversine_km(HUB, {"lat": 18.5018, "lon": 73.8636}) == pytest.approx(2.9, abs=0.05)


def test_detour_is_only_the_extra_distance_from_the_hub():
    options = rank(shelter("far", km=5), shelter("near", km=1))
    assert options["far"].detour_km == pytest.approx(3, abs=0.01)
    assert options["near"].detour_km == 0
    assert options["far"].score == pytest.approx(10 / 4, abs=0.01)
    assert options["near"].score == pytest.approx(10)
    assert list(options) == ["near", "far"]


def test_critical_beats_a_shorter_detour():
    options = rank(shelter("close", km=2.5), shelter("critical", km=3, severity="CRITICAL"))
    assert options["critical"].score == pytest.approx(2 * 10 / 2, abs=0.02)
    assert list(options) == ["critical", "close"]


def test_ten_km_from_the_hub_is_the_limit():
    assert list(rank(shelter("in", km=9.9), shelter("out", km=10.1))) == ["in"]


def test_a_shelter_must_have_room_for_the_whole_claim():
    assert list(rank(shelter("small", km=1, open_qty=9), shelter("exact", km=1, open_qty=10))) == ["exact"]


def test_stale_need_halves_the_score_and_is_flagged():
    options = rank(shelter("fresh", km=1, hours_old=4), shelter("stale", km=1, hours_old=4.1))
    assert (options["fresh"].stale, options["stale"].stale) == (False, True)
    assert options["stale"].score == pytest.approx(options["fresh"].score / 2)


def test_code_frost_sends_blankets_further_to_a_critical_shelter():
    near, critical = shelter("near", km=1), shelter("critical", km=3.5, severity="CRITICAL")  # 1.5 km extra
    calm, frost = rank(near, critical), rank(near, critical, code_frost=True)
    assert (list(calm), list(frost)) == (["near", "critical"], ["critical", "near"])
    assert frost["critical"].score == pytest.approx(calm["critical"].score * 1.5)
    assert frost["near"].score == calm["near"].score


def test_equal_scores_have_a_stable_order():
    assert list(rank(shelter("b", km=1), shelter("a", km=1))) == ["a", "b"]


@pytest.mark.parametrize(
    ("quantities", "surplus", "chosen"),
    [
        ([5, 15, 8], 15, [15]),
        ([5, 15, 8], 14, [8, 5]),
        ([20], 15, []),  # never split a claim
        ([4, 4, 4], 9, [4, 4]),
        ([3], 0, []),
    ],
)
def test_excess_claims_are_picked_biggest_first_within_the_surplus(quantities, surplus, chosen):
    claims = [{"claim_id": f"c{n}", "qty": qty} for n, qty in enumerate(quantities)]
    assert [claim["qty"] for claim in pick_excess(claims, surplus)] == chosen
