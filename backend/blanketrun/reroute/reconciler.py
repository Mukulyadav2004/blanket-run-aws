"""Find new homes for blankets on their way to a shelter that no longer needs them.

This only writes proposals. Nothing moves until the volunteer accepts one.
"""

import hashlib
import time
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal

from aws_lambda_powertools import Logger, single_metric
from aws_lambda_powertools.metrics import MetricUnit
from botocore.exceptions import ClientError

from blanketrun.common import alerts
from blanketrun.common.store import get_table, load_session, session_pk
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.common.weather import load_weather
from blanketrun.reroute.scorer import Option, pick_excess, rank_options
from blanketrun.reroute.wording import Plan, plan_reroute
from blanketrun.scenarios import SCENARIOS

logger = Logger()

IN_FLIGHT = ("CLAIMED", "PICKED_UP", "OVERDUE")
PROPOSAL_LIFETIME = timedelta(minutes=5)
MAX_OPTIONS = 3
AI_SECONDS = 10  # for all claims of one run together, well within the Lambda timeout


def reconcile(sid: str, shelter_id: str, sku: str) -> list[str]:
    """Propose a reroute for each claim that is too much for the shelter. Return the new proposal ids.

    Safe to repeat: a claim with a live proposal is left alone, and proposal ids are deterministic.
    """
    items = load_session(get_table(), sid)
    if not items:
        return []  # the session expired
    session = _Session(items, sku, utc_now())
    need = session.needs.get(shelter_id)
    if need is None or need["open_qty"] >= 0:
        return []  # solved in the meantime

    version = int(need["version"])
    live = [r for r in session.reroutes if r["from_shelter"] == shelter_id and session.is_live(r)]
    # Answered or expired proposals for this very edit are not repeated.
    settled = {
        r["claim_id"] for r in session.reroutes if r["need_version"] == version and r["status"] != "SUPERSEDED"
    }
    skip = settled | {r["claim_id"] for r in live}
    surplus = -int(need["open_qty"]) - sum(int(r["qty"]) for r in live)
    claims = [c for c in session.claims if c["shelter_id"] == shelter_id and c["claim_id"] not in skip]

    created = []
    ai_deadline = time.monotonic() + AI_SECONDS
    for claim in pick_excess(claims, surplus):
        options = session.options_for(claim)[:MAX_OPTIONS]
        if not options:
            logger.warning("No shelter can take this claim", extra={"sid": sid, "claim_id": claim["claim_id"]})
            alerts.nowhere_to_go(sid, claim, session.shelters[shelter_id]["name"])
            continue
        plan = plan_reroute(
            options,
            sku=sku,
            qty=claim["qty"],
            source_name=session.shelters[shelter_id]["name"],
            shelter_names={shelter["name"] for shelter in session.shelters.values()},
            session_flag=session.ai_enabled,
            seconds=ai_deadline - time.monotonic(),
        )
        chosen = options[plan.choice]
        reroute_id = _proposal_id(sid, claim["claim_id"], version, session.superseded(claim, version))
        if _put(_proposal(sid, reroute_id, claim, version, chosen, plan, session)):
            session.promised[chosen.shelter_id] += claim["qty"]
            created.append(reroute_id)
            with single_metric(
                name="RerouteProposed", unit=MetricUnit.Count, value=1, namespace="BlanketRun"
            ) as metric:
                metric.add_dimension("decision_source", plan.source)
    if not created:
        logger.warning("Surplus without a new proposal", extra={"sid": sid, "shelter_id": shelter_id, "sku": sku})
    return created


class _Session:
    """One item type of a session, as of one consistent read."""

    def __init__(self, items: list[dict], sku: str, now: datetime):
        def rows(entity_type: str) -> list[dict]:
            return [item for item in items if item["entity_type"] == entity_type]

        def by_id(entity_type: str) -> dict[str, dict]:
            return {row["SK"].split("#", 1)[1]: row for row in rows(entity_type)}

        self.now = now
        [meta] = rows("SESSION")
        self.ai_enabled = meta["ai_enabled"]
        self.code_frost = load_weather(SCENARIOS[meta["scenario"]].PLACE, now)["code_frost"]
        self.hubs, self.shelters = by_id("HUB"), by_id("SHELTER")
        self.needs = {row["shelter_id"]: row for row in rows("SHELTER_NEED") if row["sku"] == sku}
        self.claims = [
            {**row, "claim_id": claim_id, "qty": int(row["qty"])}
            for claim_id, row in by_id("CLAIM").items()
            if row["sku"] == sku and row["status"] in IN_FLIGHT
        ]
        self.reroutes = [row for row in rows("REROUTE") if row["sku"] == sku]
        # What live proposals would bring to each shelter, so that two of them do not count on the same need.
        self.promised: dict[str, int] = defaultdict(int)
        for row in filter(self.is_live, self.reroutes):
            self.promised[row["to_shelter"]] += int(row["qty"])

    def is_live(self, reroute: dict) -> bool:
        return reroute["status"] == "PROPOSED" and reroute["expires_at"] > iso(self.now)

    def superseded(self, claim: dict, version: int) -> int:
        return sum(
            r["claim_id"] == claim["claim_id"] and r["need_version"] == version and r["status"] == "SUPERSEDED"
            for r in self.reroutes
        )

    def options_for(self, claim: dict) -> list[Option]:
        hub, source = self.hubs.get(claim["hub_id"]), self.shelters.get(claim["shelter_id"])
        if hub is None or "lat" not in hub or source is None:  # storm hubs are not on the map
            return []
        candidates = [
            {
                **shelter,
                "shelter_id": shelter_id,
                "open_qty": int(self.needs[shelter_id]["open_qty"]) - self.promised[shelter_id],
            }
            for shelter_id, shelter in self.shelters.items()
            if shelter_id != claim["shelter_id"] and shelter_id in self.needs
        ]
        return rank_options(
            qty=claim["qty"],
            hub=hub,
            source=source,
            candidates=candidates,
            now=self.now,
            code_frost=self.code_frost,
        )


def _proposal_id(sid: str, claim_id: str, need_version: int, superseded: int) -> str:
    """The same edit always gives the same id, so a retry cannot propose twice.

    When the target filled up, the next proposal for that edit needs an id of its own.
    """
    parts = [sid, claim_id, str(need_version)] + ([str(superseded)] if superseded else [])
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def _proposal(
    sid: str, reroute_id: str, claim: dict, need_version: int, target: Option, plan: Plan, session: _Session
) -> dict:
    return {
        "PK": session_pk(sid),
        "SK": f"REROUTE#{reroute_id}",
        "entity_type": "REROUTE",
        "ttl": claim["ttl"],
        "status": "PROPOSED",
        "claim_id": claim["claim_id"],
        "volunteer_id": claim["volunteer_id"],
        "from_shelter": claim["shelter_id"],
        "to_shelter": target.shelter_id,
        "sku": claim["sku"],
        "qty": claim["qty"],
        "need_version": need_version,
        "detour_km": _decimal(target.detour_km),
        "score": _decimal(target.score),
        "code_frost": session.code_frost,
        "stale": target.stale,
        "decision_source": plan.source,
        "rationale": plan.rationale,
        "volunteer_message": plan.volunteer_message,
        "created_at": iso(session.now),
        "expires_at": iso(session.now + PROPOSAL_LIFETIME),
    }


def _decimal(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def _put(proposal: dict) -> bool:
    try:
        get_table().put_item(Item=proposal, ConditionExpression="attribute_not_exists(PK)")
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        return False
    return True
