"""Emails to the coordinator, for the few things that need a person. Simulated claims never send one.

An alert that cannot be sent is logged and counted. It never undoes or blocks the work it is about.
"""

from aws_lambda_powertools import Logger, single_metric
from aws_lambda_powertools.metrics import MetricUnit

from blanketrun.common import ports
from blanketrun.common.store import get_table, session_pk
from blanketrun.common.words import amount

logger = Logger()


def late_delivery(sid: str, claim: dict) -> None:
    person, what, where = _person(claim), _what(claim), _shelter(sid, claim["shelter_id"])
    _send(
        sid,
        claim,
        f"Late: {what} for {where}",
        f"{person} picked up {what} for {where} and has not delivered them in time. Please call {person}.",
    )


def timer_failed(sid: str, claim: dict) -> None:
    person, what, where = _person(claim), _what(claim), _shelter(sid, claim["shelter_id"])
    _send(
        sid,
        claim,
        f"Please check on {person}",
        f"The timer for {person}'s {what} for {where} failed. Nothing was moved. Please check where they are.",
    )


def nowhere_to_go(sid: str, claim: dict, shelter: str) -> None:
    person, what = _person(claim), _what(claim)
    _send(
        sid,
        claim,
        f"No shelter for {what}",
        f"{shelter} has enough, but {person} is still bringing {what}. "
        f"No other shelter nearby can take all of them. Please tell {person} where to go.",
    )


def _send(sid: str, claim: dict, subject: str, text: str) -> None:
    if claim["simulated"]:
        return
    try:
        ports.alert(_plain(subject), f"{text}\n\nBoard: {sid}\n")
        count("AlertSent")
    except Exception:
        logger.exception("Could not send the alert", extra={"sid": sid, "subject": subject})
        count("AlertFailed")


def count(name: str) -> None:
    """Count AlertSent or AlertFailed."""
    with single_metric(name=name, unit=MetricUnit.Count, value=1, namespace="BlanketRun"):
        pass


def _plain(subject: str) -> str:
    """SNS accepts only short ASCII subjects."""
    return subject.replace("’", "'").encode("ascii", "replace").decode()[:100]


def _what(claim: dict) -> str:
    return amount(int(claim["qty"]), claim["sku"])


def _person(claim: dict) -> str:
    return claim["volunteer_id"].removeprefix("vol:").title()


def _shelter(sid: str, shelter_id: str) -> str:
    item = get_table().get_item(Key={"PK": session_pk(sid), "SK": f"SHELTER#{shelter_id}"}, ConsistentRead=True)
    return item.get("Item", {}).get("name", "a shelter")
