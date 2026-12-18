"""A volunteer answers a reroute proposal."""

from aws_lambda_powertools import Logger

from blanketrun.common import ports
from blanketrun.common.store import get_table, public_row, session_pk
from blanketrun.common.timefmt import iso, utc_now
from blanketrun.ledger.deliveries import get_claim
from blanketrun.ledger.errors import ProposalClosed, ProposalNotFound, SurplusGone, TargetFilled
from blanketrun.ledger.operations import move_quantity, update_claim, update_row
from blanketrun.ledger.tx import ConditionFailed, transact

logger = Logger()


def accept(sid: str, reroute_id: str) -> dict:
    """Move the claim to the proposed shelter and return {claim, proposal}. All of it happens, or nothing."""
    proposal, now = _open_proposal(sid, reroute_id)
    claim_id, qty, sku = proposal["claim_id"], int(proposal["qty"]), proposal["sku"]
    source, target = proposal["from_shelter"], proposal["to_shelter"]
    try:
        transact(
            [
                move_quantity(
                    sid,
                    f"NEED#{source}#{sku}",
                    qty,
                    take="pledged_qty",
                    give="open_qty",
                    condition="open_qty <= :surplus",  # the source must still have all of it to spare
                    values={":surplus": -qty},
                ),
                move_quantity(
                    sid, f"NEED#{target}#{sku}", qty, take="open_qty", give="pledged_qty", condition="open_qty >= :q"
                ),
                update_claim(
                    sid,
                    claim_id,
                    "SET shelter_id = :target, rerouted_from = :source",
                    "#status IN (:claimed, :picked_up, :overdue) AND shelter_id = :source",
                    {
                        ":target": target,
                        ":source": source,
                        ":claimed": "CLAIMED",
                        ":picked_up": "PICKED_UP",
                        ":overdue": "OVERDUE",
                    },
                ),
                _answer(sid, reroute_id, "ACCEPTED", now),
            ]
        )
    except ConditionFailed as failure:
        if failure.failed(3):
            raise _closed(get_proposal(sid, reroute_id)) from None
        if failure.failed(2):  # delivered, expired or moved in the meantime
            _supersede(sid, reroute_id)
            _reconcile_again(sid, source, sku)  # the surplus may still be there, for another claim
            raise ProposalClosed({"status": "SUPERSEDED"}) from None
        _supersede(sid, reroute_id)
        _reconcile_again(sid, source, sku)  # for another target, or another claim that fits a smaller surplus
        if failure.failed(0):
            current = failure.current_item(0)
            raise SurplusGone({"open_qty": int(current["open_qty"]["N"])} if current else None) from None
        current = failure.current_item(1)
        raise TargetFilled({"open_qty": int(current["open_qty"]["N"])} if current else None) from None
    return {"claim": get_claim(sid, claim_id), "proposal": _public(get_proposal(sid, reroute_id))}


def decline(sid: str, reroute_id: str) -> dict:
    """The volunteer keeps going to the original shelter. Somebody else on the way there may be asked instead."""
    proposal, now = _open_proposal(sid, reroute_id)
    try:
        transact([_answer(sid, reroute_id, "DECLINED", now)])
    except ConditionFailed:
        raise _closed(get_proposal(sid, reroute_id)) from None
    _reconcile_again(sid, proposal["from_shelter"], proposal["sku"])
    return {"proposal": _public(get_proposal(sid, reroute_id))}


def get_proposal(sid: str, reroute_id: str) -> dict:
    key = {"PK": session_pk(sid), "SK": f"REROUTE#{reroute_id}"}
    item = get_table().get_item(Key=key, ConsistentRead=True).get("Item")
    if item is None:
        raise ProposalNotFound()
    return item


def _open_proposal(sid: str, reroute_id: str) -> tuple[dict, str]:
    proposal, now = get_proposal(sid, reroute_id), iso(utc_now())
    if proposal["status"] != "PROPOSED" or proposal["expires_at"] <= now:
        raise _closed(proposal)
    return proposal, now


def _answer(sid: str, reroute_id: str, status: str, now: str) -> dict:
    return update_row(
        sid,
        f"REROUTE#{reroute_id}",
        "SET #status = :status, answered_at = :now",
        "#status = :proposed AND expires_at > :now",
        {":status": status, ":now": now, ":proposed": "PROPOSED"},
    )


def _supersede(sid: str, reroute_id: str) -> None:
    try:
        transact(
            [
                update_row(
                    sid,
                    f"REROUTE#{reroute_id}",
                    "SET #status = :status",
                    "#status = :proposed",
                    {":status": "SUPERSEDED", ":proposed": "PROPOSED"},
                )
            ]
        )
    except ConditionFailed:
        pass  # somebody else closed it first


def _reconcile_again(sid: str, shelter_id: str, sku: str) -> None:
    try:
        ports.start_reconcile({"sid": sid, "shelter_id": shelter_id, "sku": sku})
    except Exception:
        logger.exception("Could not start the reconciler")  # the volunteer still needs an answer


def _closed(proposal: dict) -> ProposalClosed:
    expired = proposal["status"] == "PROPOSED"
    return ProposalClosed({"status": "EXPIRED" if expired else proposal["status"]})


def _public(proposal: dict) -> dict:
    return public_row(proposal, "reroute_id")
