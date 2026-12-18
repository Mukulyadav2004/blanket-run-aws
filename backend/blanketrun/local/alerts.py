"""Stands in for SNS: prints the email to the server log instead of sending it."""

import logging

logger = logging.getLogger(__name__)


def print_email(subject: str, message: str) -> None:
    logger.info("Email to the coordinator (not sent)\nSubject: %s\n\n%s", subject, message)
