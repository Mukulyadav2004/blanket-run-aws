"""ReconcilerFn: invoked asynchronously when a shelter has more on the way than it needs.

event = {sid, shelter_id, sku, quiet?}. An exception makes Lambda try again, twice.
"""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common.metrics import count, metrics
from blanketrun.reroute.reconciler import reconcile

logger = Logger()
tracer = Tracer()


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    logger.append_keys(sid=event["sid"], shelter_id=event["shelter_id"], sku=event["sku"])
    count("Reconciles")
    created = reconcile(event["sid"], event["shelter_id"], event["sku"], quiet=event.get("quiet", False))
    logger.info("Reconciled", extra={"proposals": created})
    return {"proposals": created}
