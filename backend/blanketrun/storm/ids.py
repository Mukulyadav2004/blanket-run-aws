"""Storm hubs and shelters are named storm-<run>. Run ids sort by time."""

import secrets
import time

PREFIX = "storm-"


def new_run_id() -> str:
    return f"{int(time.time() * 1000):012x}{secrets.token_hex(2)}"


def is_storm_place(place_id: str) -> bool:
    return place_id.startswith(PREFIX)
