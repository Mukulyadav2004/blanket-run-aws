import logging

import boto3
import pytest
from botocore.stub import Stubber

from blanketrun.common import alerts, ports
from blanketrun.common.store import get_table
from blanketrun.lease.handler import handler
from blanketrun.ledger.claims import commit_claim
from blanketrun.ledger.deliveries import pickup
from blanketrun.ledger.needs import set_need
from blanketrun.local.alerts import print_email
from blanketrun.local.app import LambdaContext
from blanketrun.reroute.reconciler import reconcile

SID, SKU = "abcd1234", "BLANKET_WOOL"


@pytest.fixture
def emails(monkeypatch):
    sent = []
    monkeypatch.setattr(ports, "alert", lambda subject, message: sent.append((subject, message)))
    return sent


def claim(simulated=False):
    body = {"hub_id": "alpha", "shelter_id": "b", "sku": SKU, "qty": 5}
    cmd = {"sid": SID, "actor": "vol:rohit", "idem_key": "k", "pickup_lease_s": 60, "ttl": 1}
    return commit_claim({**cmd, "simulated": simulated, "body": body})["claim"]["claim_id"]


def lease(action, claim_id, **extra):
    return handler({"action": action, "sid": SID, "claim_id": claim_id, **extra}, LambdaContext("LeaseFn"))


def test_a_late_delivery_sends_one_email_even_if_the_workflow_retries(session, emails):
    claim_id = claim()
    pickup(SID, claim_id, 120)
    assert [lease("delivery_deadline", claim_id)["status"] for _ in range(2)] == ["OVERDUE", "OVERDUE"]
    [(subject, message)] = emails
    assert subject == "Late: 5 blankets for Swargate Bus Stand Shelter"
    assert "Please call Rohit" in message and SID in message


def test_an_expired_pickup_needs_nobody(session, emails):
    lease("pickup_deadline", claim())
    assert emails == []


def test_simulated_claims_never_send_an_email(session, emails):
    claim_id = claim(simulated=True)
    pickup(SID, claim_id, 120)
    lease("delivery_deadline", claim_id)
    lease("failsafe", claim_id, error={"Error": "Boom"})
    assert emails == []


def test_a_failed_timer_sends_an_email_unless_the_claim_is_gone(session, emails):
    lease("failsafe", "nope", error={"Error": "Boom"})
    assert emails == []
    lease("failsafe", claim(), error={"Error": "Boom"})
    assert [subject for subject, _ in emails] == ["Please check on Rohit"]


def test_a_surplus_that_fits_nowhere_sends_an_email(session, emails):
    for shelter_id in ("b", "c"):
        set_need(SID, shelter_id, SKU, 0)
    set_need(SID, "a", SKU, 0)
    assert reconcile(SID, "a", SKU) == []
    [(subject, message)] = emails
    assert subject == "No shelter for 15 blankets"
    assert "Please tell Maya where to go" in message


def test_an_email_that_cannot_be_sent_does_not_undo_the_work(session, monkeypatch):
    def broken(*_):
        raise RuntimeError("no topic")

    monkeypatch.setattr(ports, "alert", broken)
    claim_id = claim()
    pickup(SID, claim_id, 120)
    assert lease("delivery_deadline", claim_id) == {"status": "OVERDUE"}
    item = get_table().get_item(Key={"PK": f"SESS#{SID}", "SK": f"CLAIM#{claim_id}"})["Item"]
    assert item["status"] == "OVERDUE"


@pytest.mark.parametrize("lookup", ["blanketrun.lease.handler.get_claim", "blanketrun.common.alerts._shelter"])
@pytest.mark.parametrize("action", ["delivery_deadline", "failsafe"])
def test_a_lookup_that_fails_never_fails_the_transition(session, emails, monkeypatch, lookup, action):
    def throttled(*_):
        raise RuntimeError("throttled")

    counted = []
    claim_id = claim()
    pickup(SID, claim_id, 120)
    monkeypatch.setattr(lookup, throttled)
    monkeypatch.setattr(alerts, "count", counted.append)
    result = lease(action, claim_id, error={"Error": "Boom"})
    assert result["status"] == ("OVERDUE" if action == "delivery_deadline" else "PICKED_UP")
    assert session()[f"CLAIM#{claim_id}"]["status"] == result["status"]
    assert (emails, counted) == ([], ["AlertFailed"])


def test_subjects_are_short_ascii():
    assert alerts._plain("Late: 5 kids’ jackets") == "Late: 5 kids' jackets"
    assert len(alerts._plain("é" * 200)) == 100


def test_alert_publishes_to_the_topic(monkeypatch):
    client = boto3.client("sns")
    monkeypatch.setattr(ports, "_client", lambda service: client)
    monkeypatch.setenv("ALERT_TOPIC_ARN", "arn:aws:sns:ap-southeast-2:123456789012:alerts")
    wanted = {"TopicArn": "arn:aws:sns:ap-southeast-2:123456789012:alerts", "Subject": "s", "Message": "m"}
    with Stubber(client) as stubber:
        stubber.add_response("publish", {"MessageId": "1"}, wanted)
        ports.alert("s", "m")


def test_local_mode_prints_the_email(caplog):
    with caplog.at_level(logging.INFO):
        print_email("Late", "Please call Rohit.")
    assert "not sent" in caplog.text and "Subject: Late" in caplog.text and "Please call Rohit." in caplog.text
