"""StreamRouterFn: the only consumer of the table's stream."""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common import ports
from blanketrun.common.metrics import count, metrics
from blanketrun.stream.router import route

logger = Logger()
tracer = Tracer()


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    count("StreamRecords", len(event["Records"]))
    changed, failures = set(), []
    for record in event["Records"]:
        try:
            changed.add(route(record))
        except Exception:
            logger.exception("Stream record failed")
            # Lambda delivers everything from this record on again, so there is no point in going on.
            failures = [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]
            break
    _tell_pages(changed - {None})
    return {"batchItemFailures": failures}


def _tell_pages(sids: set[str]) -> None:
    """One event per session and batch: a storm is one refresh, not fifty."""
    for sid in sids:
        try:
            ports.publish(sid)
        except Exception:
            count("PublishFailed")
            logger.exception("Publish failed; pages will catch up on their next poll", extra={"sid": sid})
