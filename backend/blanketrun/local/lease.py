"""Stands in for the Step Functions lease workflow."""

import logging
import threading
from collections.abc import Callable
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class LeaseTimers:
    def __init__(self, handler: Callable[[dict], dict | None]):
        self._handler = handler
        self._timers: dict[str, threading.Timer] = {}
        self._lock = threading.Lock()

    def schedule(self, name: str, deadline: str, event: dict) -> bool:
        """Call the handler with `event` at `deadline` (YYYY-MM-DDTHH:MM:SSZ).

        A name can be used once, like a Step Functions execution name. Return False if it is taken.
        """
        delay = (datetime.fromisoformat(deadline) - datetime.now(timezone.utc)).total_seconds()
        timer = threading.Timer(max(0.0, delay), self._fire, args=(name, event))
        timer.daemon = True
        with self._lock:
            if name in self._timers:
                return False
            self._timers[name] = timer
            timer.start()
        return True

    def stop(self) -> None:
        with self._lock:
            for timer in self._timers.values():
                timer.cancel()

    def _fire(self, name: str, event: dict) -> None:
        try:
            self._handler(event)
        except Exception:
            logger.exception("Lease handler failed for %s", name)
