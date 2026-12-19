"""Do a demo action once per Idempotency-Key, so that a repeated request gets the first result."""

import os
from collections.abc import Callable

from aws_lambda_powertools.event_handler import APIGatewayHttpResolver
from aws_lambda_powertools.utilities.idempotency import (
    DynamoDBPersistenceLayer,
    IdempotencyConfig,
    idempotent_function,
)

from blanketrun.api.errors import json_response
from blanketrun.common.store import CLIENT_CONFIG


def _mark_replay(result: dict, _record) -> dict:
    return {**result, "replayed": True}


once_config = IdempotencyConfig(
    event_key_jmespath="[sid, action, idem_key]",
    payload_validation_jmespath="body",
    raise_on_no_idempotency_key=True,
    expires_after_seconds=3600,
    response_hook=_mark_replay,
)
_persistence = DynamoDBPersistenceLayer(table_name=os.environ["IDEMPOTENCY_TABLE"], boto_config=CLIENT_CONFIG)


def once(app: APIGatewayHttpResolver, sid: str, action: str, body: dict, work: Callable[[], dict]):
    """Answer with the result of work. The key is optional: without one, every request does the work.

    While the first request is still running, a repeated one is refused with IN_PROGRESS.
    """
    key = app.current_event.headers.get("idempotency-key")
    if not key:
        return json_response(200, work())
    result = _first_time(request={"sid": sid, "action": action, "idem_key": key, "body": body}, work=work)
    replayed = result.pop("replayed", False)
    return json_response(200, result, headers={"X-Idempotent-Replay": "true"} if replayed else None)


@idempotent_function(data_keyword_argument="request", config=once_config, persistence_store=_persistence)
def _first_time(request: dict, work: Callable[[], dict]) -> dict:
    return work()
