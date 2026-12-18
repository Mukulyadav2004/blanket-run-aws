"""Placeholders for Lambda handlers that do not exist yet. Replace each one in the task that adds the real handler."""

import logging

logger = logging.getLogger(__name__)


def reconciler(event: dict) -> None:  # until T14
    logger.info("reconciler stub: %s", event)
