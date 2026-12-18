from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.logging import correlation_paths

from blanketrun.api.errors import install_error_handlers, json_response
from blanketrun.api.requests import int_field, json_body, session_meta
from blanketrun.common.metrics import count, metrics
from blanketrun.ledger.claims import idempotency_config
from blanketrun.storm.runner import run_storm

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()
install_error_handlers(app)

MAX_UNIQUE = 64  # one thread and one connection each


@app.post("/sessions/<sid>/demo/storm")
@tracer.capture_method
def storm(sid: str):
    body = json_body(app)
    unique = int_field(body, "unique", 1, MAX_UNIQUE, default=45)
    replays = int_field(body, "replays", 0, MAX_UNIQUE, default=5)
    stock = int_field(body, "stock", 1, MAX_UNIQUE, default=10)
    report = run_storm(session_meta(sid), sid, unique, replays, stock)
    logger.info("Storm finished", extra={"sid": sid, "report": report})
    return json_response(200, report)


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP, clear_state=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics
def handler(event, context):
    count("Requests")
    idempotency_config.register_lambda_context(context)
    return app.resolve(event, context)
