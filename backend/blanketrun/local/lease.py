"""Stands in for the ClaimLease state machine, with timers instead of Wait states."""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime

logger = logging.getLogger(__name__)


class LeaseWorkflows:
    def __init__(self, lease_fn: Callable[[dict], dict]):
        self._lease_fn = lease_fn
        self._names: set[str] = set()
        self._timers: set[threading.Timer] = set()
        self._stopped = False
        self._lock = threading.Lock()

    def start(self, name: str, workflow_input: dict) -> bool:
        """Start a workflow for {sid, claim_id, lease_expires_at}. A name works once; return False if it is taken."""
        with self._lock:
            if name in self._names:
                return False
            self._names.add(name)
        self._wait(workflow_input["lease_expires_at"], self._check_pickup, workflow_input)
        return True

    def stop(self) -> None:
        with self._lock:
            self._stopped = True
            for timer in self._timers:
                timer.cancel()

    def _wait(self, deadline: str, then: Callable[[dict], None], workflow_input: dict) -> None:
        delay = (datetime.fromisoformat(deadline) - datetime.now(UTC)).total_seconds()

        def fire() -> None:
            with self._lock:
                self._timers.discard(timer)
            then(workflow_input)

        timer = threading.Timer(max(0.0, delay), fire)
        timer.daemon = True
        with self._lock:
            if not self._stopped:
                self._timers.add(timer)
                timer.start()

    def _check_pickup(self, workflow_input: dict) -> None:
        result = self._call("pickup_deadline", workflow_input)
        if result and result["status"] == "PICKED_UP":
            self._wait(result["delivery_due_at"], self._check_delivery, workflow_input)

    def _check_delivery(self, workflow_input: dict) -> None:
        self._call("delivery_deadline", workflow_input)

    def _call(self, action: str, workflow_input: dict) -> dict | None:
        event = {"sid": workflow_input["sid"], "claim_id": workflow_input["claim_id"]}
        try:
            return self._lease_fn({"action": action, **event})
        except Exception as error:
            logger.exception("Lease workflow failed")
            try:
                failure = {"Error": type(error).__name__, "Cause": str(error)}
                self._lease_fn({"action": "failsafe", **event, "error": failure})
            except Exception:
                logger.exception("Lease failsafe failed")
            return None
