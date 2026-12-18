"""ReconcilerFn: invoked asynchronously when a shelter has more on the way than it needs.

event = {sid, shelter_id, sku}. An exception makes Lambda try again, twice.
"""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.reroute.reconciler import reconcile

logger = Logger()
tracer = Tracer()


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
def handler(event, context):
    logger.append_keys(sid=event["sid"], shelter_id=event["shelter_id"], sku=event["sku"])
    created = reconcile(event["sid"], event["shelter_id"], event["sku"])
    logger.info("Reconciled", extra={"proposals": created})
    return {"proposals": created}
