import json

import boto3
import pytest
from botocore.stub import Stubber

from blanketrun.common.store import to_attributes
from blanketrun.local.app import LambdaContext
from blanketrun.stream import ports
from blanketrun.stream.handler import handler

PK = "SESS#abcd1234"
CLAIM = {
    "PK": PK,
    "SK": "CLAIM#c1",
    "entity_type": "CLAIM",
    "status": "CLAIMED",
    "lease_expires_at": "2026-12-18T06:01:00Z",
}
NEED = {
    "PK": PK,
    "SK": "NEED#a#BLANKET_WOOL",
    "entity_type": "SHELTER_NEED",
    "shelter_id": "a",
    "sku": "BLANKET_WOOL",
    "open_qty": 5,
    "version": 1,
}


def record(event_name, new=None, old=None, number="1"):
    change = {"SequenceNumber": number}
    if new:
        change["NewImage"] = to_attributes(new)
    if old:
        change["OldImage"] = to_attributes(old)
    return {"eventName": event_name, "dynamodb": change}


def run(*records):
    result = handler({"Records": list(records)}, LambdaContext("StreamRouterFn"))
    return [failure["itemIdentifier"] for failure in result["batchItemFailures"]]


@pytest.fixture
def calls(monkeypatch):
    """Record what the router sets in motion: (port, arguments)."""
    made = []
    for name in ("start_lease", "start_reconcile", "publish"):
        monkeypatch.setattr(ports, name, lambda *args, name=name: made.append((name, args)))
    return made


def made_by(calls, port):
    return [args for name, args in calls if name == port]


def test_a_new_claim_starts_its_lease(calls):
    assert run(record("INSERT", CLAIM)) == []
    workflow_input = {"sid": "abcd1234", "claim_id": "c1", "lease_expires_at": "2026-12-18T06:01:00Z"}
    assert made_by(calls, "start_lease") == [("abcd1234-c1", workflow_input)]


@pytest.mark.parametrize(
    "other",
    [
        record("INSERT", {**CLAIM, "status": "PICKED_UP"}),  # the seeded claim
        record("MODIFY", CLAIM, CLAIM),
        record("REMOVE", old=CLAIM),
        record("INSERT", NEED),
    ],
)
def test_nothing_else_starts_a_lease(calls, other):
    assert run(other) == []
    assert made_by(calls, "start_lease") == []


@pytest.mark.parametrize(
    ("event_name", "old", "new", "expected"),
    [
        ("MODIFY", {}, {"open_qty": -15, "version": 2}, 1),  # "need met" while blankets are on the way
        ("MODIFY", {}, {"open_qty": 0, "version": 2}, 0),
        ("MODIFY", {"open_qty": -15}, {"open_qty": -10}, 0),  # a claim moved, not the desk
        ("INSERT", {}, {"open_qty": -15}, 0),
    ],
)
def test_only_a_desk_edit_with_surplus_starts_a_reconcile(calls, event_name, old, new, expected):
    run(record(event_name, {**NEED, **new}, {**NEED, **old} if event_name == "MODIFY" else None))
    reconciles = made_by(calls, "start_reconcile")
    assert len(reconciles) == expected
    if expected:
        event = {"sid": "abcd1234", "shelter_id": "a", "sku": "BLANKET_WOOL", "need_version": 2}
        assert reconciles == [(event,)]


def test_a_failed_start_reports_that_record_and_stops(calls, monkeypatch):
    started = []

    def start_lease(name, _):
        if name.endswith("c2"):
            raise RuntimeError("throttled")
        started.append(name)

    monkeypatch.setattr(ports, "start_lease", start_lease)
    records = [record("INSERT", {**CLAIM, "SK": f"CLAIM#c{n}"}, number=str(n)) for n in (1, 2, 3)]
    assert run(*records) == ["2"]
    assert started == ["abcd1234-c1"]


def test_a_failed_publish_does_not_fail_the_record(calls, monkeypatch):
    def broken(*_):
        raise RuntimeError("no connection")

    monkeypatch.setattr(ports, "publish", broken)
    assert run(record("INSERT", CLAIM)) == []
    assert len(made_by(calls, "start_lease")) == 1


@pytest.fixture
def step_functions(monkeypatch):
    client = boto3.client("stepfunctions")
    monkeypatch.setattr(ports, "_client", lambda service: client)
    monkeypatch.setenv("LEASE_STATE_MACHINE_ARN", "arn:aws:states:ap-south-1:123456789012:stateMachine:lease")
    with Stubber(client) as stubber:
        yield stubber


def test_start_lease_calls_step_functions(step_functions):
    step_functions.add_response(
        "start_execution",
        {"executionArn": "arn:aws:states:ap-south-1:123456789012:execution:lease:n", "startDate": 0},
        {
            "stateMachineArn": "arn:aws:states:ap-south-1:123456789012:stateMachine:lease",
            "name": "n",
            "input": json.dumps({"sid": "s"}),
        },
    )
    assert ports.start_lease("n", {"sid": "s"}) is True


def test_a_lease_that_already_exists_counts_as_started(step_functions):
    step_functions.add_client_error("start_execution", "ExecutionAlreadyExists")
    assert ports.start_lease("n", {}) is False


def test_other_start_errors_are_raised(step_functions):
    step_functions.add_client_error("start_execution", "ThrottlingException")
    with pytest.raises(Exception, match="ThrottlingException"):
        ports.start_lease("n", {})
