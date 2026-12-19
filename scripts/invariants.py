"""Check the ledger invariants of one session.

The table name comes from $TABLE_NAME, or else from the BlanketRunStack outputs.
With --url, the session is read from the board of that API instead (for `make local`).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from blanketrun.common.invariants import check
from blanketrun.common.store import load_session
from blanketrun.common.topology import DEFAULT_REGION

REGION = os.environ.get("REGION") or DEFAULT_REGION
STACK = "BlanketRunStack"


def table_name() -> str:
    if name := os.environ.get("TABLE_NAME"):
        return name
    [stack] = boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK)["Stacks"]
    return next(o["OutputValue"] for o in stack["Outputs"] if o["OutputKey"] == "TableName")


def items_from_table(sid: str) -> list[dict]:
    items = load_session(boto3.resource("dynamodb", region_name=REGION).Table(table_name()), sid)
    return items if any(item["SK"] == "META" for item in items) else []


def items_from_board(url: str, sid: str) -> list[dict]:
    try:
        with urllib.request.urlopen(f"{url}/sessions/{sid}/board") as response:
            board = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise
    return board["stock"] + board["needs"] + board["claims"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sid", required=True)
    parser.add_argument("--url", help="API base URL, e.g. http://localhost:8787")
    args = parser.parse_args()
    sid = args.sid

    items = items_from_board(args.url, sid) if args.url else items_from_table(sid)
    if not items:
        print(f"Session {sid} not found", file=sys.stderr)
        return 1

    results = check(items)
    for result in results:
        print(f"{'PASS' if result['ok'] else 'FAIL'}  invariant {result['invariant']}: {result['detail']}")
    return 0 if all(result["ok"] for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
