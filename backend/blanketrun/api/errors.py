"""The error shape shared by every function behind the HTTP API: {code, message, live?}."""

import json

from aws_lambda_powertools import Logger
from aws_lambda_powertools.event_handler import APIGatewayHttpResolver, Response, content_types
from aws_lambda_powertools.utilities.idempotency.exceptions import (
    IdempotencyAlreadyInProgressError,
    IdempotencyValidationError,
)

from blanketrun.ledger.errors import Contention, LedgerError

logger = Logger()

RETRY_AFTER_MS = 250
# Ledger refusals are 409 unless listed here.
LEDGER_STATUS = {
    "CONTENTION": 503,
    "KEY_REQUIRED": 400,
    "NOT_YOUR_CLAIM": 403,
    "UNKNOWN_ITEM": 404,
    "CLAIM_NOT_FOUND": 404,
    "PROPOSAL_NOT_FOUND": 404,
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def json_response(status: int, body: dict, headers: dict[str, str] | None = None) -> Response:
    return Response(
        status_code=status, content_type=content_types.APPLICATION_JSON, body=json.dumps(body), headers=headers
    )


def error_response(status: int, code: str, message: str, **extra) -> Response:
    return json_response(status, {"code": code, "message": message, **extra})


def install_error_handlers(app: APIGatewayHttpResolver) -> None:
    @app.exception_handler(ApiError)
    def on_api_error(error: ApiError) -> Response:
        return error_response(error.status, error.code, error.message)

    @app.exception_handler(LedgerError)
    def on_ledger_error(error: LedgerError) -> Response:
        extra = {"live": error.live} if error.live is not None else {}
        if isinstance(error, Contention):
            extra["retry_after_ms"] = RETRY_AFTER_MS
        return error_response(LEDGER_STATUS.get(error.code, 409), error.code, error.message, **extra)

    @app.exception_handler(IdempotencyAlreadyInProgressError)
    def on_in_progress(_: Exception) -> Response:
        return error_response(409, "IN_PROGRESS", "This request is already being processed.")

    @app.exception_handler(IdempotencyValidationError)
    def on_key_reused(_: Exception) -> Response:
        return error_response(422, "KEY_REUSED", "This Idempotency-Key was already used for a different request.")

    @app.not_found
    def on_unknown_route(_: Exception) -> Response:
        return error_response(404, "NOT_FOUND", "No such route.")

    @app.exception_handler(Exception)
    def on_unexpected_error(_: Exception) -> Response:
        logger.exception("Unhandled error")
        return error_response(500, "INTERNAL", "Something went wrong.")
