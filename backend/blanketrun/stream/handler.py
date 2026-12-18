"""StreamRouterFn: the only consumer of the table's stream."""

from aws_lambda_powertools import Logger, Tracer

from blanketrun.common.metrics import count, metrics
from blanketrun.stream.router import route

logger = Logger()
tracer = Tracer()


@logger.inject_lambda_context(clear_state=True)
@tracer.capture_lambda_handler
@metrics.log_metrics
def handler(event, context):
    count("StreamRecords", len(event["Records"]))
    for record in event["Records"]:
        try:
            route(record)
        except Exception:
            logger.exception("Stream record failed")
            # Lambda delivers everything from this record on again, so there is no point in going on.
            return {"batchItemFailures": [{"itemIdentifier": record["dynamodb"]["SequenceNumber"]}]}
    return {"batchItemFailures": []}
