"""Over-the-wire storm: send concurrent claims, then replays, through the HTTP API and check the result.

It creates its own session and claims BLANKET_WOOL one at a time from hub alpha for shelter b.
At most --concurrency requests are in flight, because a new AWS account runs few Lambdas at once.
"""

import argparse
import asyncio
import sys
import uuid
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from blanketrun.common.invariants import check

HUB, SHELTER, SKU = "alpha", "b", "BLANKET_WOOL"
MAX_TRIES = 10


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8787")
    parser.add_argument("--unique", type=int, default=45)
    parser.add_argument("--replays", type=int, default=5)
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()
    semaphore = asyncio.Semaphore(args.concurrency)

    async with httpx.AsyncClient(base_url=args.url.rstrip("/"), timeout=30) as client:
        sid = (await client.post("/sessions")).raise_for_status().json()["sid"]

        async def board() -> dict:
            return (await client.get(f"/sessions/{sid}/board")).raise_for_status().json()

        async def claim(number: int, key: str) -> httpx.Response:
            async with semaphore:
                for attempt in range(MAX_TRIES):
                    response = await client.post(
                        f"/sessions/{sid}/claims",
                        headers={"X-Actor": f"vol:sim-{number:02d}", "Idempotency-Key": key},
                        json={"hub_id": HUB, "shelter_id": SHELTER, "sku": SKU, "qty": 1},
                    )
                    if response.status_code not in (429, 503):
                        break
                    await asyncio.sleep(0.25 * (attempt + 1))
                return response

        stock, need = find_rows(await board())
        expected = min(args.unique, stock["available_qty"], need["open_qty"])
        keys = {number: str(uuid.uuid4()) for number in range(1, args.unique + 1)}
        answers = await asyncio.gather(*(claim(*item) for item in keys.items()))
        responses = dict(zip(keys, answers, strict=True))
        winners = {number: r.json()["claim"]["claim_id"] for number, r in responses.items() if r.status_code == 201}
        outcomes = Counter("COMMITTED" if r.status_code == 201 else code(r) for r in responses.values())

        repeated = list(winners)[: args.replays]
        replays = await asyncio.gather(*(claim(number, keys[number]) for number in repeated))
        replays_ok = sum(
            r.status_code == 201
            and r.headers.get("x-idempotent-replay") == "true"
            and r.json()["claim"]["claim_id"] == winners[number]
            for number, r in zip(repeated, replays, strict=True)
        )
        after = await board()

    stock_after, _ = find_rows(after)
    refused = outcomes["OUT_OF_STOCK"] + outcomes["NEED_FILLED"]
    checks = [
        ("committed", outcomes["COMMITTED"], expected),
        ("refused", refused, args.unique - expected),
        ("distinct claim ids", len(set(winners.values())), expected),
        ("replays with the original claim", replays_ok, min(args.replays, expected)),
        ("stock deducted", stock["available_qty"] - stock_after["available_qty"], expected),
    ]
    results = [(name, actual == wanted, f"{actual} (expected {wanted})") for name, actual, wanted in checks]
    results += [
        (f"invariant {r['invariant']}", r["ok"], r["detail"])
        for r in check(after["stock"] + after["needs"] + after["claims"])
    ]
    print(f"session {sid}: {dict(outcomes)}")
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    return 0 if all(ok for _, ok, _ in results) else 1


def code(response: httpx.Response) -> str:
    try:
        return response.json()["code"]
    except (ValueError, KeyError):
        return f"HTTP_{response.status_code}"


def find_rows(board: dict) -> tuple[dict, dict]:
    stock = next(row for row in board["stock"] if (row["hub_id"], row["sku"]) == (HUB, SKU))
    need = next(row for row in board["needs"] if (row["shelter_id"], row["sku"]) == (SHELTER, SKU))
    return stock, need


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
