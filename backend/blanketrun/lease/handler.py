"""LeaseFn: the lease workflow calls it when a deadline passes.

event = {action: "pickup_deadline" | "delivery_deadline", sid, claim_id}
It returns the claim's {status, delivery_due_at?}. Running it twice is harmless.
"""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common.metrics import count, metrics
from blanketrun.ledger.leases import expire_pickup, mark_overdue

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
    result = ACTIONS[action](sid, claim_id)
    if result["status"] in METRICS:
        count(METRICS[result["status"]])
    logger.info("Deadline checked", extra={"action": action, "result": result})
    return result
