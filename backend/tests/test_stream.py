import io
import json

import boto3
import pytest
from botocore.stub import Stubber

from blanketrun.common import ports
from blanketrun.common.store import to_attributes
from blanketrun.local.app import LambdaContext
from blanketrun.stream import router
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
        event = {"sid": "abcd1234", "shelter_id": "a", "sku": "BLANKET_WOOL"}
        assert reconciles == [(event,)]


@pytest.mark.parametrize(
    ("old", "new", "opened"),
    [
        ({"open_qty": 10}, {"open_qty": 20}, True),  # the desk asks for more, or a claim expired
        ({"open_qty": -15}, {"open_qty": 5}, True),
        ({"open_qty": -15}, {"open_qty": 0}, False),  # its surplus left, but it needs nothing
        ({"open_qty": 10}, {"open_qty": 5}, False),
        ({"open_qty": 90, "shelter_id": "storm-1"}, {"open_qty": 91, "shelter_id": "storm-1"}, False),
    ],
)
def test_more_room_somewhere_helps_shelters_with_surplus(calls, monkeypatch, old, new, opened):
    others = [
        {**NEED, "shelter_id": "full", "open_qty": -15},
        {**NEED, "shelter_id": "other-item", "open_qty": -3, "sku": "JACKET_CHILD"},
        {**NEED, "shelter_id": "c"},
        CLAIM,
    ]
    monkeypatch.setattr(router, "load_session", lambda _table, sid: others)
    run(record("MODIFY", {**NEED, **new}, {**NEED, **old}))
    event = {"sid": "abcd1234", "shelter_id": "full", "sku": "BLANKET_WOOL", "quiet": True}
    assert made_by(calls, "start_reconcile") == ([(event,)] if opened else [])


@pytest.mark.parametrize(("status", "reconciles"), [("DECLINED", 1), ("ACCEPTED", 0), ("SUPERSEDED", 0)])
def test_a_declined_proposal_frees_the_room_it_had_taken(calls, monkeypatch, status, reconciles):
    monkeypatch.setattr(router, "load_session", lambda _table, sid: [{**NEED, "open_qty": -15}])
    proposal = {"PK": PK, "SK": "REROUTE#r", "entity_type": "REROUTE", "status": "PROPOSED", "sku": NEED["sku"]}
    run(record("MODIFY", {**proposal, "status": status}, proposal))
    assert len(made_by(calls, "start_reconcile")) == reconciles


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


def test_one_event_per_session_and_batch(calls):
    other = {**NEED, "PK": "SESS#other000"}
    run(record("MODIFY", NEED, NEED), record("MODIFY", CLAIM, CLAIM), record("MODIFY", other, other))
    assert sorted(made_by(calls, "publish")) == [("abcd1234",), ("other000",)]


def test_records_before_a_failure_are_still_published(calls, monkeypatch):
    def broken(*_):
        raise RuntimeError("throttled")

    monkeypatch.setattr(ports, "start_lease", broken)
    assert run(record("MODIFY", NEED, NEED), record("INSERT", CLAIM, number="2")) == ["2"]
    assert made_by(calls, "publish") == [("abcd1234",)]


@pytest.fixture
def appsync(monkeypatch):
    """Answer the HTTP call to AppSync Events and return the requests it got."""
    requests, answer = [], {"successful": [{}], "failed": []}
    monkeypatch.setenv("EVENTS_HOST", "abc.appsync-api.ap-southeast-2.amazonaws.com")
    monkeypatch.setenv("AWS_REGION", "ap-southeast-2")

    def urlopen(request, timeout):
        requests.append(request)
        return io.BytesIO(json.dumps(answer).encode())

    monkeypatch.setattr(ports.urllib.request, "urlopen", urlopen)
    return requests, answer


def test_publish_sends_a_signed_event_without_data(appsync):
    [request], _ = ports.publish("abcd1234") or appsync
    assert request.full_url == "https://abc.appsync-api.ap-southeast-2.amazonaws.com/event"
    assert json.loads(request.data) == {"channel": "/sessions/abcd1234", "events": ['{"changed": true}']}
    assert "/ap-southeast-2/appsync/aws4_request" in request.get_header("Authorization")


def test_a_refused_event_is_an_error(appsync):
    appsync[1]["failed"] = [{"errorCode": 403}]
    with pytest.raises(RuntimeError, match="403"):
        ports.publish("abcd1234")


def test_without_an_events_api_publish_does_nothing(appsync, monkeypatch):
    monkeypatch.delenv("EVENTS_HOST")
    ports.publish("abcd1234")
    assert appsync[0] == []


@pytest.fixture
def step_functions(monkeypatch):
    client = boto3.client("stepfunctions")
    monkeypatch.setattr(ports, "_client", lambda service: client)
    monkeypatch.setenv("LEASE_STATE_MACHINE_ARN", "arn:aws:states:ap-southeast-2:123456789012:stateMachine:lease")
    with Stubber(client) as stubber:
        yield stubber


def test_start_lease_calls_step_functions(step_functions):
    step_functions.add_response(
        "start_execution",
        {"executionArn": "arn:aws:states:ap-southeast-2:123456789012:execution:lease:n", "startDate": 0},
        {
            "stateMachineArn": "arn:aws:states:ap-southeast-2:123456789012:stateMachine:lease",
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
