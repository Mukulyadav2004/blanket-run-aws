import io
import json
import threading
import urllib.error
from datetime import timedelta
from decimal import Decimal

import pytest

from blanketrun.api.board import build_board
from blanketrun.common.store import get_table, load_session, set_switch
from blanketrun.common.timefmt import utc_now
from blanketrun.common.weather import load_weather, save_low
from blanketrun.ledger.needs import set_need
from blanketrun.local.app import LambdaContext
from blanketrun.local.schedule import Schedule
from blanketrun.reroute.reconciler import reconcile
from blanketrun.scenarios.pune_coldwave import PLACE
from blanketrun.weather import handler as weather

SID, SKU = "abcd1234", "BLANKET_WOOL"


@pytest.fixture
def forecast(monkeypatch):
    """Answer the calls to Open-Meteo in order: a list of temperatures, or an error. Returns the URLs asked for."""
    asked = []

    def install(*answers):
        answers = list(answers)

        def urlopen(url, timeout):
            asked.append(url)
            answer = answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(json.dumps({"hourly": {"temperature_2m": answer}}).encode())

        monkeypatch.setattr(weather.urllib.request, "urlopen", urlopen)
        return asked

    return install


def run():
    return weather.handler({}, LambdaContext("WeatherFn"))


def tonight():
    return load_weather(PLACE, utc_now())


def test_the_coldest_hour_ahead_is_stored(tables, forecast):
    asked = forecast([24.1, None, 9.6, 12.0])
    assert run() == {"pune": 9.6}
    assert "latitude=18.52" in asked[0] and "forecast_hours=24" in asked[0]
    now = tonight()
    assert (now["city"], now["low_c"], now["code_frost"]) == ("Pune", 9.6, True)


@pytest.mark.parametrize(("low", "frost"), [(10.0, True), (10.1, False), (-2.0, True)])
def test_code_frost_starts_at_ten_degrees(tables, low, frost):
    save_low("pune", low, utc_now())
    assert tonight()["code_frost"] is frost


def test_one_failed_call_is_tried_again(tables, forecast):
    forecast(urllib.error.URLError("no route"), [8.0])
    assert run() == {"pune": 8.0}


def test_a_failure_replaces_the_old_reading_with_unavailable(tables, forecast):
    save_low("pune", 5.0, utc_now())
    forecast(urllib.error.URLError("no route"), {"unexpected": True})
    assert run() == {"pune": None}
    assert (tonight()["low_c"], tonight()["code_frost"]) == (None, False)


def test_weather_is_unavailable_before_the_first_run_and_when_the_schedule_stops(tables):
    assert tonight()["low_c"] is None
    save_low("pune", 5.0, utc_now() - timedelta(minutes=91))
    assert (tonight()["low_c"], tonight()["code_frost"]) == (None, False)


def test_the_board_shows_the_weather(session):
    save_low("pune", 9.0, utc_now())
    board = build_board(SID, load_session(get_table(), SID), utc_now())
    assert (board["weather"]["low_c"], board["weather"]["code_frost"]) == (9.0, True)


def test_a_simulated_cold_wave_is_for_one_session_and_keeps_the_real_reading(session):
    save_low("pune", 17.4, utc_now())
    set_switch(SID, "cold_wave", True)
    weather = build_board(SID, load_session(get_table(), SID), utc_now())["weather"]
    assert (weather["low_c"], weather["code_frost"], weather["simulated"]) == (17.4, True, True)
    assert propose()["code_frost"] is True
    assert tonight()["code_frost"] is False  # what every other session sees


def test_a_cold_wave_can_be_simulated_without_a_reading(session):
    set_switch(SID, "cold_wave", True)
    weather = build_board(SID, load_session(get_table(), SID), utc_now())["weather"]
    assert (weather["low_c"], weather["code_frost"]) == (None, True)


def propose():
    set_need(SID, "a", SKU, 0)
    [reroute_id] = reconcile(SID, "a", SKU)
    return get_table().get_item(Key={"PK": f"SESS#{SID}", "SK": f"REROUTE#{reroute_id}"})["Item"]


@pytest.mark.parametrize(("low", "factor"), [(9.0, 1.5), (15.0, 1), (None, 1)])
def test_code_frost_multiplies_the_score_and_unavailable_weather_does_not(session, low, factor):
    save_low("pune", low, utc_now())
    proposal = propose()
    assert proposal["code_frost"] is (factor == 1.5)
    base = 15 * 2 / (float(proposal["detour_km"]) + 1)
    assert float(proposal["score"]) == pytest.approx(base * factor, rel=0.01)


@pytest.mark.parametrize(("cold_wave", "target"), [(False, "c"), (True, "b")])
def test_code_frost_can_change_the_suggested_shelter(session, cold_wave, target):
    """Hadapsar moves next to the hub. Only a cold wave makes critical Swargate, further away, the better choice."""
    save_low("pune", 17.4, utc_now())
    set_switch(SID, "cold_wave", cold_wave)
    for sk, lat, lon in (("SHELTER#c", "18.5167", "73.8411"), ("SHELTER#b", "18.4850", "73.8411")):
        get_table().update_item(
            Key={"PK": f"SESS#{SID}", "SK": sk},
            UpdateExpression="SET lat = :lat, lon = :lon",
            ExpressionAttributeValues={":lat": Decimal(lat), ":lon": Decimal(lon)},
        )
    set_need(SID, "c", SKU, 15)
    assert propose()["to_shelter"] == target


def test_the_local_schedule_runs_at_once_survives_an_error_and_stops():
    runs, done = [], threading.Event()

    def work():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("boom")
        done.set()

    schedule = Schedule(0.01, work)
    schedule.start()
    assert done.wait(10)
    schedule.stop()
    count = len(runs)
    assert not schedule._thread.is_alive() and len(runs) == count
