import json
import secrets
import string

from aws_lambda_powertools import Logger, Metrics, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver, Response, content_types
from aws_lambda_powertools.event_handler.exceptions import NotFoundError
from aws_lambda_powertools.logging import correlation_paths
from aws_lambda_powertools.metrics import MetricUnit

from blanketrun.api.board import build_board
from blanketrun.common.store import get_table, load_session, write_items
from blanketrun.common.timefmt import utc_now
from blanketrun.scenarios import DEFAULT_SCENARIO, SCENARIOS

logger = Logger()
tracer = Tracer()
metrics = Metrics(namespace="BlanketRun")
app = APIGatewayHttpResolver()

SID_ALPHABET = string.ascii_lowercase + string.digits


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _json(status: int, body: dict) -> Response:
    return Response(status_code=status, content_type=content_types.APPLICATION_JSON, body=json.dumps(body))


@app.exception_handler(ApiError)
def _on_api_error(error: ApiError) -> Response:
    return _json(error.status, {"code": error.code, "message": error.message})


@app.not_found
def _on_unknown_route(_: NotFoundError) -> Response:
    return _json(404, {"code": "NOT_FOUND", "message": "No such route."})


@app.exception_handler(Exception)
def _on_unexpected_error(_: Exception) -> Response:
    logger.exception("Unhandled error")
    return _json(500, {"code": "INTERNAL", "message": "Something went wrong."})


def _request_body() -> dict:
    try:
        body = json.loads(app.current_event.decoded_body or "{}")
    except ValueError:
        raise ApiError(400, "INVALID_BODY", "The request body is not valid JSON.") from None
    if not isinstance(body, dict):
        raise ApiError(400, "INVALID_BODY", "The request body must be a JSON object.")
    return body


@app.post("/sessions")
@tracer.capture_method
def create_session():
    name = _request_body().get("scenario", DEFAULT_SCENARIO)
    scenario = SCENARIOS.get(name) if isinstance(name, str) else None
    if scenario is None:
        raise ApiError(400, "UNKNOWN_SCENARIO", f"Unknown scenario. Available: {', '.join(SCENARIOS)}.")

    sid = "".join(secrets.choice(SID_ALPHABET) for _ in range(8))
    write_items(get_table(), scenario.build(sid, utc_now()))
    metrics.add_metric(name="SessionsCreated", unit=MetricUnit.Count, value=1)
    logger.info("Session created", extra={"sid": sid, "scenario": name})
    return _json(201, {"sid": sid})


@app.get("/sessions/<sid>/board")
@tracer.capture_method
def get_board(sid: str):
    board = build_board(sid, load_session(get_table(), sid), utc_now())
    if board is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "This session does not exist or has expired.")
    return _json(200, board)


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP, clear_state=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics
def handler(event, context):
    actor = (event.get("headers") or {}).get("x-actor")  # payload v2 lower-cases header names
    if actor:
        logger.append_keys(actor=actor)
    metrics.add_metric(name="Requests", unit=MetricUnit.Count, value=1)
    return app.resolve(event, context)
