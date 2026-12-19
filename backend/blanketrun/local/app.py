"""Local mode: the real Lambda handlers behind an in-process API Gateway and DynamoDB."""

import base64
import importlib
import json
import logging
import re
import threading
import time
import uuid
from typing import NamedTuple

from blanketrun.common import ports
from blanketrun.common.topology import (
    CORS_EXPOSE_HEADERS,
    CORS_HEADERS,
    CORS_ORIGINS,
    HTTP_FUNCTIONS,
    LEASE_HANDLER,
    MAIN_TABLE,
    RECONCILER_HANDLER,
    ROUTES,
    STREAM_HANDLER,
    WEATHER_EVERY_MINUTES,
    WEATHER_HANDLER,
    Route,
)
from blanketrun.local import env
from blanketrun.local.alerts import print_email
from blanketrun.local.dynamodb import LocalDynamoDB
from blanketrun.local.invoke import invoke_async
from blanketrun.local.lease import LeaseWorkflows
from blanketrun.local.schedule import Schedule
from blanketrun.local.stream import StreamPoller

logger = logging.getLogger(__name__)

TIMEOUT_MS = 60_000


class HttpResponse(NamedTuple):
    status: int
    headers: dict[str, str]
    body: bytes


class LambdaContext:
    def __init__(self, function_name: str):
        self.function_name = function_name
        self.memory_limit_in_mb = 512
        self.invoked_function_arn = f"arn:aws:lambda:ap-southeast-2:123456789012:function:{function_name}"
        self.aws_request_id = str(uuid.uuid4())
        self._deadline = time.monotonic() + TIMEOUT_MS / 1000

    def get_remaining_time_in_millis(self) -> int:
        return max(0, int((self._deadline - time.monotonic()) * 1000))


def _route_pattern(path: str) -> re.Pattern:
    return re.compile(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", path))


class LocalApp:
    def __init__(self, weather: bool = False):
        """With weather=True, WeatherFn runs on its schedule and calls the real Open-Meteo. Tests leave it off."""
        if not env.enabled():
            raise RuntimeError(f"Local mode needs {env.FLAG}=1")
        env.apply()
        self._dynamodb = LocalDynamoDB()
        self._handlers = {}
        # Every deployed function has a process of its own and serves one event at a time. Here they
        # share one process, and with it Powertools' metrics and logger state, so they take turns.
        self._turn = threading.Lock()
        self._background: list[threading.Thread] = []
        self._routes = [(route, _route_pattern(route.path)) for route in ROUTES]
        self.leases = LeaseWorkflows(lambda event: self._invoke("LeaseFn", event))
        self.stream = StreamPoller(MAIN_TABLE.name, lambda event: self._invoke("StreamRouterFn", event))
        self.weather = (
            Schedule(WEATHER_EVERY_MINUTES * 60, lambda: self._invoke("WeatherFn", {})) if weather else None
        )

    def start(self) -> None:
        self._dynamodb.start()
        functions = {
            **HTTP_FUNCTIONS,
            "LeaseFn": LEASE_HANDLER,
            "ReconcilerFn": RECONCILER_HANDLER,
            "StreamRouterFn": STREAM_HANDLER,
            "WeatherFn": WEATHER_HANDLER,
        }
        for name, target in functions.items():
            module, attribute = target.rsplit(".", 1)
            self._handlers[name] = getattr(importlib.import_module(module), attribute)
        self._restore_ports = {name: getattr(ports, name) for name in ("start_lease", "start_reconcile", "alert")}
        ports.start_lease = self.leases.start
        ports.start_reconcile = self._start_reconcile
        ports.alert = print_email
        self.stream.start()
        if self.weather:
            self.weather.start()

    def stop(self) -> None:
        if self.weather:
            self.weather.stop()
        self.stream.stop()
        self.leases.stop()
        for thread in self._background:
            thread.join()  # nothing may touch DynamoDB once moto is gone
        for name, function in self._restore_ports.items():
            setattr(ports, name, function)
        self._dynamodb.stop()

    def _start_reconcile(self, event: dict) -> None:
        self._background = [thread for thread in self._background if thread.is_alive()]
        self._background.append(invoke_async(lambda e: self._invoke("ReconcilerFn", e), event))

    def _invoke(self, function: str, event: dict):
        with self._turn:
            return self._handlers[function](event, LambdaContext(function))

    def seed(self) -> str:
        """Create a session through the real API and return its sid."""
        response = self.request("POST", "/sessions")
        if response.status != 201:
            raise RuntimeError(f"Seeding failed: {response.body.decode()}")
        return json.loads(response.body)["sid"]

    def request(
        self, method: str, path: str, headers: dict[str, str] | None = None, body: str | None = None
    ) -> HttpResponse:
        """Do what API Gateway does: match the route, then invoke its Lambda with a v2 event."""
        headers = {name.lower(): value for name, value in (headers or {}).items()}
        path, _, query = path.partition("?")
        cors = self._cors(headers.get("origin"))
        if method == "OPTIONS":
            return HttpResponse(204, cors, b"")

        for route, pattern in self._routes:
            match = pattern.fullmatch(path)
            if match and route.method == method:
                break
        else:
            return _json_response(404, {"message": "Not Found"}, cors)

        event = _event(route, path, query, headers, match.groupdict(), body)
        try:
            result = self._invoke(route.function, event)
        except Exception:
            logger.exception("%s failed", route.function)
            return _json_response(500, {"message": "Internal Server Error"}, cors)

        payload = result.get("body") or ""
        raw = base64.b64decode(payload) if result.get("isBase64Encoded") else payload.encode()
        return HttpResponse(result["statusCode"], {**(result.get("headers") or {}), **cors}, raw)

    @staticmethod
    def _cors(origin: str | None) -> dict[str, str]:
        if origin not in CORS_ORIGINS:
            return {}
        return {
            "access-control-allow-origin": origin,
            "access-control-allow-methods": ",".join(sorted({route.method for route in ROUTES})),
            "access-control-allow-headers": ",".join(CORS_HEADERS),
            "access-control-expose-headers": ",".join(CORS_EXPOSE_HEADERS),
        }


def _json_response(status: int, body: dict, headers: dict[str, str]) -> HttpResponse:
    return HttpResponse(status, {"content-type": "application/json", **headers}, json.dumps(body).encode())


def _event(route: Route, path: str, query: str, headers: dict, path_parameters: dict, body: str | None) -> dict:
    event = {
        "version": "2.0",
        "routeKey": f"{route.method} {route.path}",
        "rawPath": path,
        "rawQueryString": query,
        "headers": headers,
        "pathParameters": path_parameters,
        "requestContext": {
            "requestId": str(uuid.uuid4()),
            "routeKey": f"{route.method} {route.path}",
            "stage": "$default",
            "http": {"method": route.method, "path": path, "protocol": "HTTP/1.1", "sourceIp": "127.0.0.1"},
        },
        "isBase64Encoded": False,
    }
    if body:
        event["body"] = body
    return event
