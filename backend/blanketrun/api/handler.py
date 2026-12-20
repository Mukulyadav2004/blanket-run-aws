import secrets
import string
import sys

from aws_lambda_powertools import Logger, Tracer
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.logging import correlation_paths

from blanketrun.api.board import build_board
from blanketrun.api.errors import ApiError, install_error_handlers, json_response
from blanketrun.api.events import MUNICIPAL_VAN
from blanketrun.api.once import once, once_config
from blanketrun.api.requests import id_field, int_field, json_body, require_owner, session_meta, volunteer
from blanketrun.common.invariants import check
from blanketrun.common.metrics import count, metrics
from blanketrun.common.store import count_refused, get_table, load_session, replace_session, set_switch, write_items
from blanketrun.common.timefmt import utc_now
from blanketrun.ledger.claims import commit_claim, idempotency_config
from blanketrun.ledger.deliveries import deliver, get_claim, pickup
from blanketrun.ledger.errors import OutOfStock
from blanketrun.ledger.needs import set_need
from blanketrun.ledger.reroutes import accept, decline, get_proposal
from blanketrun.scenarios import DEFAULT_SCENARIO, SCENARIOS
from blanketrun.storm.ids import is_storm_place

logger = Logger()
tracer = Tracer()
app = APIGatewayHttpResolver()
install_error_handlers(app)

SID_ALPHABET = string.ascii_lowercase + string.digits
MAX_CLAIM_QTY = 1000
STORY_PICKUP_LEASE_S = 20  # the story waits for this timer, so it is shorter than a visitor's own
MAX_NEED_QTY = 10_000
SEVERITIES = ("NORMAL", "CRITICAL")
CAUSES = (MUNICIPAL_VAN,)  # why a need changed, when the judge console simulates it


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
    board = build_board(sid, _settled(sid), utc_now())
    if board is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "This session does not exist or has expired.")
    return json_response(200, board)


def _settled(sid: str) -> list[dict]:
    """Read the session. A query can see half of a transaction that commits meanwhile, so look again before the board
    says that something does not add up. A real error is still there the third time."""
    for _ in range(3):
        items = load_session(get_table(), sid)
        if all(result["ok"] for result in check(items)):
            break
    return items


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
    simulated = is_storm_place(claim_body["hub_id"]) or body.get("simulated") is True
    cmd = {
        "sid": sid,
        "actor": actor,
        "idem_key": app.current_event.headers.get("idempotency-key"),
        "body": claim_body,
        "pickup_lease_s": STORY_PICKUP_LEASE_S if body.get("story") is True else int(meta["pickup_lease_s"]),
        "ttl": int(meta["ttl"]),
        "simulated": simulated,
    }
    try:
        result = commit_claim(cmd)
    except OutOfStock:
        _count_refused(sid, simulated)
        raise
    return json_response(
        201,
        {"claim": result["claim"], "lease_expires_at": result["lease_expires_at"]},
        headers={"X-Idempotent-Replay": "true"} if result.get("replayed") else None,
    )


def _count_refused(sid: str, simulated: bool) -> None:
    try:
        count_refused(sid, 1, simulated)
    except Exception:
        logger.exception("Could not count the refusal")  # the volunteer still needs to hear OUT_OF_STOCK


@app.post("/sessions/<sid>/claims/<claim_id>/pickup")
@tracer.capture_method
def pickup_claim(sid: str, claim_id: str):
    meta = session_meta(sid)
    require_owner(app, get_claim(sid, claim_id)["volunteer_id"])
    claim = pickup(sid, claim_id, int(meta["delivery_lease_s"]))
    return json_response(200, {"claim": claim, "delivery_due_at": claim["delivery_due_at"]})


@app.post("/sessions/<sid>/claims/<claim_id>/deliver")
@tracer.capture_method
def deliver_claim(sid: str, claim_id: str):
    session_meta(sid)
    require_owner(app, get_claim(sid, claim_id)["volunteer_id"])
    return json_response(200, {"claim": deliver(sid, claim_id)})


@app.put("/sessions/<sid>/shelters/<shelter_id>/needs/<sku>")
@tracer.capture_method
def update_need(sid: str, shelter_id: str, sku: str):
    body = json_body(app)
    requested_qty = int_field(body, "requested_qty", 0, MAX_NEED_QTY)
    expected_version = None
    if body.get("expected_version") is not None:
        expected_version = int_field(body, "expected_version", 1, sys.maxsize)
    severity = body.get("severity")
    if severity is not None and severity not in SEVERITIES:
        raise ApiError(400, "INVALID_BODY", f"severity must be one of {', '.join(SEVERITIES)}.")
    cause = body.get("cause")
    if cause is not None and cause not in CAUSES:
        raise ApiError(400, "INVALID_BODY", f"cause must be one of {', '.join(CAUSES)}.")
    session_meta(sid)
    return json_response(200, set_need(sid, shelter_id, sku, requested_qty, expected_version, severity, cause))


@app.post("/sessions/<sid>/reroutes/<reroute_id>/accept")
@tracer.capture_method
def accept_reroute(sid: str, reroute_id: str):
    session_meta(sid)
    require_owner(app, get_proposal(sid, reroute_id)["volunteer_id"])
    return json_response(200, accept(sid, reroute_id))


@app.post("/sessions/<sid>/reroutes/<reroute_id>/decline")
@tracer.capture_method
def decline_reroute(sid: str, reroute_id: str):
    session_meta(sid)
    require_owner(app, get_proposal(sid, reroute_id)["volunteer_id"])
    return json_response(200, decline(sid, reroute_id))


@app.put("/sessions/<sid>/demo/ai")
@tracer.capture_method
def toggle_ai(sid: str):
    """Switch AI wording for this session only. The operator's kill switch overrides it."""
    return _switch(sid, "ai_enabled")


@app.put("/sessions/<sid>/demo/cold-wave")
@tracer.capture_method
def toggle_cold_wave(sid: str):
    """Simulate a cold wave: Code Frost is on for this session, whatever the forecast says."""
    return _switch(sid, "cold_wave")


def _switch(sid: str, name: str):
    enabled = json_body(app).get("enabled")
    if not isinstance(enabled, bool):
        raise ApiError(400, "INVALID_BODY", "enabled must be true or false.")
    session_meta(sid)
    set_switch(sid, name, enabled)
    return json_response(200, {name: enabled})


@app.post("/sessions/<sid>/demo/reset")
@tracer.capture_method
def reset(sid: str):
    """Start the same session over. Timers of removed claims find nothing to do."""
    scenario = SCENARIOS[session_meta(sid)["scenario"]]

    def start_over() -> dict:
        replace_session(get_table(), sid, scenario.build(sid, utc_now()))
        logger.info("Session reset", extra={"sid": sid})
        return {"sid": sid}

    return once(app, sid, "reset", {}, start_over)


@logger.inject_lambda_context(correlation_id_path=correlation_paths.API_GATEWAY_HTTP, clear_state=True)
@tracer.capture_lambda_handler(capture_response=False)
@metrics.log_metrics
def handler(event, context):
    actor = (event.get("headers") or {}).get("x-actor")  # payload v2 lower-cases header names
    if actor:
        logger.append_keys(actor=actor)
    count("Requests")
    for config in (idempotency_config, once_config):
        config.register_lambda_context(context)  # lets a record of a timed-out call expire
    return app.resolve(event, context)
