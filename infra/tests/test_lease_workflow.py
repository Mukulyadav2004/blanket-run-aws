"""Walk the synthesized ClaimLease definition with a small interpreter for the states it uses."""

import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template

from blanketrun_stack import BlanketRunStack

LEASE, DUE = "2026-12-18T06:01:00Z", "2026-12-18T06:03:00Z"


@pytest.fixture(scope="module")
def state_machine(tmp_path_factory):
    code = tmp_path_factory.mktemp("core")
    (code / "placeholder.py").write_text("")
    stack = BlanketRunStack(cdk.App(), "BlanketRunStack", code_path=str(code), ai_code_path=str(code))
    template = Template.from_stack(stack)
    [machine] = template.find_resources("AWS::StepFunctions::StateMachine").values()
    return machine["Properties"]


@pytest.fixture(scope="module")
def definition(state_machine):
    _, parts = state_machine["DefinitionString"]["Fn::Join"]
    return json.loads("".join(part if isinstance(part, str) else "ref" for part in parts))


def lookup(data, path):
    for name in path.removeprefix("$").strip(".").split("."):
        data = data[name]
    return data


def walk(definition, lease_fn):
    """Return (states visited, deadlines waited for, LeaseFn events, final state type)."""
    data = {"sid": "s1", "claim_id": "c1", "lease_expires_at": LEASE}
    name, visited, waits, events = definition["StartAt"], [], [], []
    while True:
        state = definition["States"][name]
        visited.append(name)
        if state["Type"] in ("Succeed", "Fail"):
            return visited, waits, events, state["Type"]
        if state["Type"] == "Wait":
            waits.append(lookup(data, state["TimestampPath"]))
            name = state["Next"]
        elif state["Type"] == "Choice":
            matches = (c["Next"] for c in state["Choices"] if lookup(data, c["Variable"]) == c["StringEquals"])
            name = next(matches, state["Default"])
        elif state["Type"] == "Task":
            event = {
                key.removesuffix(".$"): lookup(data, value) if key.endswith(".$") else value
                for key, value in state["Parameters"].items()
            }
            [retry] = state["Retry"]
            assert retry["ErrorEquals"] == ["States.ALL"]
            for attempt in range(1 + retry["MaxAttempts"]):
                events.append(event)
                try:
                    result = lease_fn(event)
                except RuntimeError as error:
                    if attempt == retry["MaxAttempts"]:
                        [catch] = state["Catch"]
                        assert (catch["ErrorEquals"], catch["ResultPath"]) == (["States.ALL"], "$.error")
                        data = {**data, "error": {"Error": "RuntimeError", "Cause": str(error)}}
                        name = catch["Next"]
                else:
                    assert state["ResultPath"] == "$.result"
                    data = {**data, "result": result}
                    name = state["Next"]
                    break
        else:
            raise AssertionError(f"Unexpected state type {state['Type']}")


def test_it_is_a_standard_workflow(state_machine):
    assert state_machine["StateMachineType"] == "STANDARD"


def test_missed_pickup_ends_after_the_first_deadline(definition):
    visited, waits, events, end = walk(definition, lambda event: {"status": "EXPIRED"})
    assert visited == ["WaitPickupDeadline", "CheckPickup", "AfterPickup", "Done"]
    assert waits == [LEASE]
    assert events == [{"action": "pickup_deadline", "sid": "s1", "claim_id": "c1"}]
    assert end == "Succeed"


def test_happy_path_waits_for_the_delivery_deadline_too(definition):
    def lease_fn(event):
        if event["action"] == "pickup_deadline":
            return {"status": "PICKED_UP", "delivery_due_at": DUE}
        return {"status": "DELIVERED"}

    visited, waits, events, end = walk(definition, lease_fn)
    assert visited[-3:] == ["WaitDeliveryDeadline", "CheckDelivery", "Done"]
    assert waits == [LEASE, DUE]
    assert [event["action"] for event in events] == ["pickup_deadline", "delivery_deadline"]
    assert end == "Succeed"


@pytest.mark.parametrize("broken", ["pickup_deadline", "delivery_deadline"])
def test_failsafe_after_three_retries(definition, broken):
    def lease_fn(event):
        if event["action"] == broken:
            raise RuntimeError("boom")
        return {"status": "PICKED_UP", "delivery_due_at": DUE}

    visited, _, events, end = walk(definition, lease_fn)
    assert visited[-2:] == ["Failsafe", "LeaseFailed"]
    assert [event["action"] for event in events].count(broken) == 1 + 3
    assert events[-1] == {
        "action": "failsafe",
        "sid": "s1",
        "claim_id": "c1",
        "error": {"Error": "RuntimeError", "Cause": "boom"},
    }
    assert end == "Fail"
