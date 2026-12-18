"""Read and validate what a request carries."""

import json
import re

from aws_lambda_powertools.event_handler import APIGatewayHttpResolver

from blanketrun.api.errors import ApiError
from blanketrun.common.store import load_meta
from blanketrun.ledger.errors import NotYourClaim

ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
VOLUNTEER = re.compile(r"vol:[a-z0-9-]{1,40}")


def json_body(app: APIGatewayHttpResolver) -> dict:
    try:
        body = json.loads(app.current_event.decoded_body or "{}")
    except ValueError:
        raise ApiError(400, "INVALID_BODY", "The request body is not valid JSON.") from None
    if not isinstance(body, dict):
        raise ApiError(400, "INVALID_BODY", "The request body must be a JSON object.")
    return body


def id_field(body: dict, name: str) -> str:
    value = body.get(name)
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ApiError(400, "INVALID_BODY", f"{name} is missing or not a valid id.")
    return value


def int_field(body: dict, name: str, low: int, high: int, default: int | None = None) -> int:
    value = body.get(name, default)
    if type(value) is not int or not low <= value <= high:  # bool is an int too, so compare the type
        raise ApiError(400, "INVALID_BODY", f"{name} must be a whole number from {low} to {high}.")
    return value


def volunteer(app: APIGatewayHttpResolver) -> str:
    actor = app.current_event.headers.get("x-actor") or ""
    if not VOLUNTEER.fullmatch(actor):
        raise ApiError(400, "ACTOR_REQUIRED", "The X-Actor header must name a volunteer, for example vol:maya.")
    return actor


def require_owner(app: APIGatewayHttpResolver, volunteer_id: str) -> None:
    """Claims and proposals never change hands, so checking before the transaction is enough."""
    if app.current_event.headers.get("x-actor") != volunteer_id:
        raise NotYourClaim()


def session_meta(sid: str) -> dict:
    meta = load_meta(sid)
    if meta is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "This session does not exist or has expired.")
    return meta
