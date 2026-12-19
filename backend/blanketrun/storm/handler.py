from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.logging import correlation_paths

from blanketrun.api.errors import install_error_handlers, json_response
from blanketrun.api.once import once, once_config
from blanketrun.api.requests import int_field, json_body, session_meta
from blanketrun.common.metrics import count, metrics
from blanketrun.ledger.claims import idempotency_config
from blanketrun.storm.hub import SKU, open_storm_hub
from blanketrun.storm.ids import new_run_id
from blanketrun.storm.runner import run_storm

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()
install_error_handlers(app)

MAX_UNIQUE = 64  # one thread and one connection each
DEFAULT_STOCK = 10


@app.post("/sessions/<sid>/demo/storm")
@tracer.capture_method
def storm(sid: str):
    body = json_body(app)
    size = {
        "unique": int_field(body, "unique", 1, MAX_UNIQUE, default=45),
        "replays": int_field(body, "replays", 0, MAX_UNIQUE, default=5),
        "stock": int_field(body, "stock", 1, MAX_UNIQUE, default=DEFAULT_STOCK),
    }
    meta = session_meta(sid)

    def blow() -> dict:
        report = run_storm(meta, sid, **size)
        logger.info("Storm finished", extra={"sid": sid, "report": report})
        return report

    return once(app, sid, "storm", size, blow)


@app.post("/sessions/<sid>/demo/storm-hub")
@tracer.capture_method
def storm_hub(sid: str):
    """Set the stage for a storm that claims over HTTP (scripts/storm_http.py)."""
    stock = int_field(json_body(app), "stock", 1, MAX_UNIQUE, default=DEFAULT_STOCK)
    run = new_run_id()
    place = open_storm_hub(sid, run, stock, int(session_meta(sid)["ttl"]))
    return json_response(201, {"run_id": run, "hub_id": place, "shelter_id": place, "sku": SKU, "stock": stock})


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP, clear_state=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics
def handler(event, context):
    count("Requests")
    for config in (idempotency_config, once_config):
        config.register_lambda_context(context)
    return app.resolve(event, context)
