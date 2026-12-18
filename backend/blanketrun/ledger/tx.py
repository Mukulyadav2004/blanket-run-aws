"""Run one ledger transaction, retrying only when it collided with another one."""

import random
import time

from botocore.exceptions import ClientError

from blanketrun.common.metrics import count
from blanketrun.common.store import get_client
from blanketrun.ledger.errors import Contention

MAX_ATTEMPTS = 8
BASE_DELAY_S = 0.025
MAX_DELAY_S = 0.8
RETRYABLE = {"TransactionConflict", "ThrottlingError", "ProvisionedThroughputExceeded"}


class ConditionFailed(Exception):
    """At least one condition was false. `reasons` has one entry per transaction item, in order."""

    def __init__(self, reasons: list[dict], conflicts: int):
        super().__init__("Transaction condition failed")
        self.reasons = reasons
        self.conflicts = conflicts

    def failed(self, index: int) -> bool:
        return self.reasons[index].get("Code") == "ConditionalCheckFailed"

    def current_item(self, index: int) -> dict:
        """The item as it was, if the operation asked for ALL_OLD and the item exists."""
        return self.reasons[index].get("Item") or {}


def transact(items: list[dict]) -> int:
    """Commit the items atomically and return how many retries it took."""
    for attempt in range(MAX_ATTEMPTS):
        try:
            # No ClientRequestToken: idempotency is handled by Powertools only.
            get_client().transact_write_items(TransactItems=items)
            return attempt
        except ClientError as error:
            if error.response["Error"]["Code"] != "TransactionCanceledException":
                raise
            reasons = error.response.get("CancellationReasons", [])
            codes = {reason.get("Code") for reason in reasons}
            if "ConditionalCheckFailed" in codes:
                raise ConditionFailed(reasons, attempt) from None
            if not codes & RETRYABLE:
                raise
        count("ClaimConflictRetry")
        if attempt < MAX_ATTEMPTS - 1:
            time.sleep(random.uniform(0, min(MAX_DELAY_S, BASE_DELAY_S * 2**attempt)))  # full jitter
    raise Contention(conflicts=MAX_ATTEMPTS)
