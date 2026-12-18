"""Stands in for an asynchronous Lambda invoke (InvocationType=Event)."""

import logging
import threading
from collections.abc import Callable

logger = logging.getLogger(__name__)


def invoke_async(handler: Callable[[dict], object], event: dict) -> threading.Thread:
    def run() -> None:
        try:
            handler(event)
        except Exception:
            logger.exception("Async handler failed")

    thread = threading.Thread(target=run, name="async-invoke", daemon=True)
    thread.start()
    return thread
