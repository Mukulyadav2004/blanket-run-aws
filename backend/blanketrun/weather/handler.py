"""WeatherFn: runs on a schedule and stores tonight's low for each city.

The forecast comes from Open-Meteo, which is free and needs no key (CC BY 4.0, credited in the web app).
"""

import json
import urllib.parse
import urllib.request

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common.metrics import count, metrics
from blanketrun.common.timefmt import utc_now
from blanketrun.common.weather import save_low
from blanketrun.scenarios import SCENARIOS

logger = Logger()
tracer = Tracer()

URL = "https://api.open-meteo.com/v1/forecast"
TIMEOUT_S = 4
TRIES = 2


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    places = {scenario.PLACE["city"]: scenario.PLACE for scenario in SCENARIOS.values()}
    lows = {}
    for city, place in places.items():
        lows[city] = _low_or_none(place)
        # A failure is stored too: "unavailable" is honest, an old number is not.
        save_low(city, lows[city], utc_now())
        count("WeatherFailed" if lows[city] is None else "WeatherUpdated")
    logger.info("Weather stored", extra={"lows": lows})
    return lows


def _low_or_none(place: dict) -> float | None:
    for _ in range(TRIES):
        try:
            return fetch_low(place["lat"], place["lon"])
        except Exception:
            logger.warning("Could not read the forecast", exc_info=True)
    return None


def fetch_low(lat: float, lon: float) -> float:
    """The lowest temperature of the next 24 hours, in °C."""
    query = {"latitude": lat, "longitude": lon, "hourly": "temperature_2m", "forecast_hours": 24, "timezone": "UTC"}
    with urllib.request.urlopen(f"{URL}?{urllib.parse.urlencode(query)}", timeout=TIMEOUT_S) as response:
        temperatures = json.load(response)["hourly"]["temperature_2m"]
    return float(min(value for value in temperatures if value is not None))
