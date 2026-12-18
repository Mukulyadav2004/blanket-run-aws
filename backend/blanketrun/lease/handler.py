"""LeaseFn: the lease workflow calls it when a deadline passes.

event = {action: "pickup_deadline" | "delivery_deadline" | "failsafe", sid, claim_id, error?}
It returns the claim's {status, delivery_due_at?}. Running it twice is harmless.
"""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common.metrics import count, metrics
from blanketrun.ledger.leases import expire_pickup, mark_overdue, record_failure

logger = Logger()
tracer = Tracer()

ACTIONS = {"pickup_deadline": expire_pickup, "delivery_deadline": mark_overdue}
METRICS = {"EXPIRED": "LeaseExpired", "OVERDUE": "DeliveryOverdue"}


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    action, sid, claim_id = event["action"], event["sid"], event["claim_id"]
    logger.append_keys(sid=sid, claim_id=claim_id)
    count("LeaseChecks")
    if action == "failsafe":
        count("LeaseFailed")
        logger.error("Lease workflow failed", extra={"error": event["error"]})
        return record_failure(sid, claim_id, event["error"])
    result = ACTIONS[action](sid, claim_id)
    if result["status"] in METRICS:
        count(METRICS[result["status"]])
    logger.info("Deadline checked", extra={"action": action, "result": result})
    return result
