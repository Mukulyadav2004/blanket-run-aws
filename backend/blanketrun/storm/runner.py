"""Concurrency storm: many volunteers claim the same small stock at once, through the real ledger code."""

import random
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from aws_lambda_powertools import Logger

from blanketrun.common.invariants import check
from blanketrun.common.store import count_refused, get_table, load_session, session_pk, write_items
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.errors import Contention, LedgerError
from blanketrun.storm.hub import SKU, open_storm_hub
from blanketrun.storm.ids import new_run_id

logger = Logger()

CLIENT_RETRIES = 5
CLIENT_RETRY_DELAY_S = 0.25
BARRIER_TIMEOUT_S = 10
PICKUP_LEASE_S = 15  # short, so the storm is over for good soon after its report


@dataclass
class Outcome:
    cmd: dict
    code: str  # COMMITTED, a ledger error code, or ERROR
    conflicts: int
    latency_ms: float
    result: dict | None = None


def run_storm(meta: dict, sid: str, unique: int, replays: int, stock: int) -> dict:
    """Run one storm on a fresh hub, so that storms never disturb each other, and return its report."""
    run, ttl = new_run_id(), int(meta["ttl"])
    place = open_storm_hub(sid, run, stock, ttl)

    commands = [
        {
            "sid": sid,
            "actor": f"vol:sim-{number:02d}",
            "idem_key": str(uuid.uuid4()),
            "body": {"hub_id": place, "shelter_id": place, "sku": SKU, "qty": 1},
            "pickup_lease_s": PICKUP_LEASE_S,
            "ttl": ttl,
            "simulated": True,
        }
        for number in range(1, unique + 1)
    ]
    outcomes = _all_at_once(commands)
    winners = [outcome for outcome in outcomes if outcome.code == "COMMITTED"]
    repeated = winners[:replays]
    replayed = _all_at_once([winner.cmd for winner in repeated])

    rows = [item for item in load_session(get_table(), sid) if place in (item.get("hub_id"), item.get("shelter_id"))]
    invariants = _verify(rows, stock, unique, replays, winners, repeated, replayed)
    codes = Counter(outcome.code for outcome in outcomes)
    latencies = sorted(outcome.latency_ms for outcome in outcomes)
    report = {
        "run_id": run,
        "unique": unique,
        "stock": stock,
        "committed": codes.pop("COMMITTED", 0),
        "out_of_stock": codes.pop("OUT_OF_STOCK", 0),
        "other": dict(codes),
        "replays": len(replayed),
        "replays_ok": sum(_same_claim(*pair) for pair in zip(repeated, replayed, strict=True)),
        "conflict_retries": sum(outcome.conflicts for outcome in outcomes + replayed),
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "invariants": invariants,
        "passed": all(invariant["ok"] for invariant in invariants),
    }
    write_items(
        get_table(),
        [
            {
                "PK": session_pk(sid),
                "SK": f"STORM#{run}",
                "entity_type": "STORM_RUN",
                "ttl": ttl,
                "created_at": iso(utc_now()),
                **report,
            }
        ],
    )
    count_refused(sid, report["out_of_stock"], simulated=True)
    return report


def _all_at_once(commands: list[dict]) -> list[Outcome]:
    if not commands:
        return []
    barrier = threading.Barrier(len(commands))

    def volunteer(cmd: dict) -> Outcome:
        barrier.wait(BARRIER_TIMEOUT_S)
        return _claim_like_a_client(cmd)

    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        return list(pool.map(volunteer, commands))


def _claim_like_a_client(cmd: dict) -> Outcome:
    """Try again after CONTENTION, as the web client does."""
    started, conflicts = time.perf_counter(), 0

    def outcome(code: str, result: dict | None = None) -> Outcome:
        return Outcome(cmd, code, conflicts, (time.perf_counter() - started) * 1000, result)

    for retry in range(CLIENT_RETRIES + 1):
        try:
            result = commit_claim(cmd)
            conflicts += 0 if result.get("replayed") else result["retries"]
            return outcome("COMMITTED", result)
        except Contention as error:
            conflicts += error.conflicts
            if retry < CLIENT_RETRIES:
                # Not all at the same moment, or the same claims would collide again.
                time.sleep(CLIENT_RETRY_DELAY_S * random.uniform(0.5, 1.5))
        except LedgerError as error:
            conflicts += error.conflicts
            return outcome(error.code)
        except Exception:
            logger.exception("Storm claim failed")
            return outcome("ERROR")
    return outcome(Contention.code)


def _same_claim(first: Outcome, replay: Outcome) -> bool:
    return (
        replay.code == "COMMITTED"
        and replay.result.get("replayed") is True
        and replay.result["claim"]["claim_id"] == first.result["claim"]["claim_id"]
    )


def _verify(
    rows: list[dict],
    stock: int,
    unique: int,
    replays: int,
    winners: list[Outcome],
    repeated: list[Outcome],
    replayed: list[Outcome],
) -> list[dict]:
    [hub] = [row for row in rows if row["entity_type"] == "HUB_STOCK"]
    claims = [row for row in rows if row["entity_type"] == "CLAIM"]
    expected = min(stock, unique)
    winner_ids = {winner.result["claim"]["claim_id"] for winner in winners}
    stored_ids = {row["SK"].split("#", 1)[1] for row in claims}
    replays_ok = sum(_same_claim(*pair) for pair in zip(repeated, replayed, strict=True))
    claimed = sum(int(row["qty"]) for row in claims if row["status"] == "CLAIMED")

    results = [
        ("Every available item was claimed", int(hub["available_qty"]), stock - expected),
        ("Reserved stock equals the claims allowed", int(hub["reserved_qty"]), expected),
        ("Claimed quantity equals reserved stock", claimed, expected),
        ("Each winner got its own claim", len(winner_ids), expected),
        ("The table holds exactly the winners' claims", len(stored_ids & winner_ids), len(stored_ids | winner_ids)),
        ("Replays returned the original claim", replays_ok, min(replays, expected)),
    ]
    report = [
        {"name": name, "ok": actual == wanted, "detail": f"{actual} of {wanted}" if wanted else str(actual)}
        for name, actual, wanted in results
    ]
    for result in check(rows):
        name = f"Ledger invariant {result['invariant']}"
        report.append({"name": name, "ok": result["ok"], "detail": result["detail"]})
    return report


def _percentile(ordered: list[float], percent: int) -> int:
    """Nearest-rank percentile, in whole milliseconds."""
    return round(ordered[max(0, -(-len(ordered) * percent // 100) - 1)])
