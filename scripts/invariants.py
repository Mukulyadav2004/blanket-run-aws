"""Check the ledger invariants of one deployed session.

The table name comes from $TABLE_NAME, or else from the BlanketRunStack outputs.
"""

import argparse
import os
import sys
from pathlib import Path

import boto3

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from blanketrun.common.invariants import check  # noqa: E402
from blanketrun.common.store import load_session  # noqa: E402

REGION = "ap-south-1"
STACK = "BlanketRunStack"


def table_name() -> str:
    if name := os.environ.get("TABLE_NAME"):
        return name
    [stack] = boto3.client("cloudformation", region_name=REGION).describe_stacks(StackName=STACK)["Stacks"]
    return next(o["OutputValue"] for o in stack["Outputs"] if o["OutputKey"] == "TableName")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sid", required=True)
    sid = parser.parse_args().sid

    items = load_session(boto3.resource("dynamodb", region_name=REGION).Table(table_name()), sid)
    if not any(item["SK"] == "META" for item in items):
        print(f"Session {sid} not found", file=sys.stderr)
        return 1

    results = check(items)
    for result in results:
        print(f"{'PASS' if result['ok'] else 'FAIL'}  invariant {result['invariant']}: {result['detail']}")
    return 0 if all(result["ok"] for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
