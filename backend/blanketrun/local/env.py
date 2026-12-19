"""Environment for the Lambda handlers in local mode. Apply it before importing any handler."""

import os

from blanketrun.common.topology import IDEMPOTENCY_TABLE, MAIN_TABLE

FLAG = "BLANKETRUN_LOCAL"


def enabled() -> bool:
    return os.environ.get(FLAG) == "1"


def apply() -> None:
    os.environ.pop("AWS_PROFILE", None)
    os.environ.update(
        # Fake credentials: local mode can never reach a real account.
        AWS_ACCESS_KEY_ID="local",
        AWS_SECRET_ACCESS_KEY="local",
        AWS_SESSION_TOKEN="local",
        AWS_DEFAULT_REGION="ap-southeast-2",
        TABLE_NAME=MAIN_TABLE.name,
        IDEMPOTENCY_TABLE=IDEMPOTENCY_TABLE.name,
        AI_AVAILABLE="false",  # no Bedrock: the deterministic fallback is used
        POWERTOOLS_SERVICE_NAME="blanketrun",
        POWERTOOLS_TRACE_DISABLED="true",
    )
