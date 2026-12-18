"""What gets deployed: tables, functions and routes.

Shared by the CDK stack and local mode, so the two cannot drift apart.
"""

from typing import NamedTuple


class TableDef(NamedTuple):
    name: str
    partition_key: str
    sort_key: str | None
    ttl_attribute: str
    stream: str | None = None


class Route(NamedTuple):
    method: str
    path: str
    function: str


MAIN_TABLE = TableDef("BlanketRunTable", "PK", "SK", "ttl", stream="NEW_AND_OLD_IMAGES")
IDEMPOTENCY_TABLE = TableDef("BlanketRunIdempotency", "id", None, "expiration")

# Function name -> Lambda handler, for the functions behind the HTTP API.
HTTP_FUNCTIONS = {"ApiFn": "blanketrun.api.handler.handler"}

ROUTES = [
    Route("POST", "/sessions", "ApiFn"),
    Route("GET", "/sessions/{sid}/board", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims/{id}/pickup", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims/{id}/deliver", "ApiFn"),
]

CORS_ORIGINS = ["http://localhost:5173"]
CORS_HEADERS = ["content-type", "idempotency-key", "x-actor"]
CORS_EXPOSE_HEADERS = ["x-idempotent-replay"]
