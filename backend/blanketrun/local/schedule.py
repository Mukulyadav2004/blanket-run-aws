"""Stands in for an EventBridge Scheduler schedule: runs at once, then at every interval."""

import logging
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)


class Schedule:
    def __init__(self, every_s: float, run: Callable[[], object]):
        self._every_s = every_s
        self._run = run
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="schedule", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._thread.is_alive():
            self._thread.join()

    def _loop(self) -> None:
        while True:
            try:
                self._run()
            except Exception:
                logger.exception("Scheduled run failed")
            if self._stopping.wait(self._every_s):
                return
