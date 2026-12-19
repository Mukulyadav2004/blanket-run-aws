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
    throttle: tuple[int, int] | None = None  # (requests per second, burst), if not the default


MAIN_TABLE = TableDef("BlanketRunTable", "PK", "SK", "ttl", stream="NEW_AND_OLD_IMAGES")
IDEMPOTENCY_TABLE = TableDef("BlanketRunIdempotency", "id", None, "expiration")

# Function name -> Lambda handler, for the functions behind the HTTP API.
HTTP_FUNCTIONS = {
    "ApiFn": "blanketrun.api.handler.handler",
    "StormFn": "blanketrun.storm.handler.handler",
}

# The functions behind events.
LEASE_HANDLER = "blanketrun.lease.handler.handler"
STREAM_HANDLER = "blanketrun.stream.handler.handler"
RECONCILER_HANDLER = "blanketrun.reroute.handler.handler"
WEATHER_HANDLER = "blanketrun.weather.handler.handler"

# The stream delivers only rows of these types. Audit, storm and session rows never reach the router.
STREAM_ENTITY_TYPES = ["HUB_STOCK", "SHELTER_NEED", "CLAIM", "REROUTE"]
STREAM_BATCH_SIZE = 100
STREAM_RETRIES = 3

WEATHER_EVERY_MINUTES = 30

EVENTS_NAMESPACE = "sessions"  # pages listen on the channel /sessions/<sid>

DEFAULT_REGION = "ap-southeast-2"  # Sydney; the environment variable REGION overrides it
# Nova Lite is called in this Region, wherever the stack runs.
BEDROCK_REGION = "ap-southeast-2"
NOVA_MODEL = "amazon.nova-lite-v1:0"
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_KEY_PARAMETER = "/blanketrun/groq_api_key"  # a SecureString that the operator creates
AI_PARAMETER = "/blanketrun/ai_enabled"  # the operator's kill switch for AI wording; missing means on

DEFAULT_THROTTLE = (20, 40)
EXPENSIVE_THROTTLE = (1, 2)

ROUTES = [
    Route("POST", "/sessions", "ApiFn", EXPENSIVE_THROTTLE),
    Route("GET", "/sessions/{sid}/board", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims/{id}/pickup", "ApiFn"),
    Route("POST", "/sessions/{sid}/claims/{id}/deliver", "ApiFn"),
    Route("PUT", "/sessions/{sid}/shelters/{id}/needs/{sku}", "ApiFn"),
    Route("POST", "/sessions/{sid}/reroutes/{id}/accept", "ApiFn"),
    Route("POST", "/sessions/{sid}/reroutes/{id}/decline", "ApiFn"),
    Route("PUT", "/sessions/{sid}/demo/ai", "ApiFn"),
    Route("PUT", "/sessions/{sid}/demo/cold-wave", "ApiFn"),
    Route("POST", "/sessions/{sid}/demo/reset", "ApiFn", EXPENSIVE_THROTTLE),
    Route("POST", "/sessions/{sid}/demo/storm", "StormFn", EXPENSIVE_THROTTLE),
    Route("POST", "/sessions/{sid}/demo/storm-hub", "StormFn", EXPENSIVE_THROTTLE),
]

CORS_ORIGINS = ["http://localhost:5173"]
CORS_HEADERS = ["content-type", "idempotency-key", "x-actor"]
CORS_EXPOSE_HEADERS = ["x-idempotent-replay"]
