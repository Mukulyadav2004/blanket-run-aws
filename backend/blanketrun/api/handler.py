import secrets
import string

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.logging import correlation_paths

from blanketrun.api.board import build_board
from blanketrun.api.errors import ApiError, install_error_handlers, json_response
from blanketrun.api.requests import id_field, int_field, json_body, session_meta, volunteer
from blanketrun.common.metrics import count, metrics
from blanketrun.common.store import get_table, load_session, write_items
from blanketrun.common.timefmt import utc_now
from blanketrun.ledger.claims import commit_claim, idempotency_config
from blanketrun.scenarios import DEFAULT_SCENARIO, SCENARIOS

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()
install_error_handlers(app)

SID_ALPHABET = string.ascii_lowercase + string.digits
MAX_CLAIM_QTY = 1000


@app.post("/sessions")
@tracer.capture_method
def create_session():
    name = json_body(app).get("scenario", DEFAULT_SCENARIO)
    scenario = SCENARIOS.get(name) if isinstance(name, str) else None
    if scenario is None:
        raise ApiError(400, "UNKNOWN_SCENARIO", f"Unknown scenario. Available: {', '.join(SCENARIOS)}.")

    sid = "".join(secrets.choice(SID_ALPHABET) for _ in range(8))
    write_items(get_table(), scenario.build(sid, utc_now()))
    count("SessionsCreated")
    logger.info("Session created", extra={"sid": sid, "scenario": name})
    return json_response(201, {"sid": sid})


@app.get("/sessions/<sid>/board")
@tracer.capture_method
def get_board(sid: str):
    board = build_board(sid, load_session(get_table(), sid), utc_now())
    if board is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "This session does not exist or has expired.")
    return json_response(200, board)


@app.post("/sessions/<sid>/claims")
@tracer.capture_method
def create_claim(sid: str):
    actor, body = volunteer(app), json_body(app)
    claim_body = {
        "hub_id": id_field(body, "hub_id"),
        "shelter_id": id_field(body, "shelter_id"),
        "sku": id_field(body, "sku"),
        "qty": int_field(body, "qty", 1, MAX_CLAIM_QTY),
    }
    meta = session_meta(sid)
    result = commit_claim(
        {
            "sid": sid,
            "actor": actor,
            "idem_key": app.current_event.headers.get("idempotency-key"),
            "body": claim_body,
            "pickup_lease_s": int(meta["pickup_lease_s"]),
            "ttl": int(meta["ttl"]),
            "simulated": False,
        }
    )
    return json_response(
        201,
        {"claim": result["claim"], "lease_expires_at": result["lease_expires_at"]},
        headers={"X-Idempotent-Replay": "true"} if result.get("replayed") else None,
    )


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP, clear_state=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics
def handler(event, context):
    actor = (event.get("headers") or {}).get("x-actor")  # payload v2 lower-cases header names
    if actor:
        logger.append_keys(actor=actor)
    count("Requests")
    idempotency_config.register_lambda_context(context)  # lets a record of a timed-out call expire
    return app.resolve(event, context)
