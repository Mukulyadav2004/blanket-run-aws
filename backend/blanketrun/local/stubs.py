"""Placeholders for Lambda handlers that do not exist yet. Replace each one in the task that adds the real handler."""

import logging

logger = logging.getLogger(__name__)


def stream_router(event: dict) -> dict:  # until T12
    logger.debug("stream router stub: %d records", len(event["Records"]))
    return {"batchItemFailures": []}
