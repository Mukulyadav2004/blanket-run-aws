import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Fake credentials, so a test can never reach a real account.
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_DEFAULT_REGION="ap-south-1",
    TABLE_NAME="BlanketRunTable",
    IDEMPOTENCY_TABLE="BlanketRunIdempotency",
    POWERTOOLS_SERVICE_NAME="blanketrun",
    POWERTOOLS_TRACE_DISABLED="true",
)
os.environ.pop("AWS_PROFILE", None)

import moto  # noqa: E402, F401  (imported first, so that it patches every boto3 client)
import pytest  # noqa: E402
from moto import mock_aws  # noqa: E402

from blanketrun.common.store import get_table, load_session, write_items  # noqa: E402
from blanketrun.common.timefmt import utc_now  # noqa: E402
from blanketrun.common.topology import IDEMPOTENCY_TABLE, MAIN_TABLE  # noqa: E402
from blanketrun.local.dynamodb import create_table  # noqa: E402
from blanketrun.scenarios import pune_coldwave  # noqa: E402

SID = "abcd1234"


@pytest.fixture
def tables():
    with mock_aws():
        create_table(MAIN_TABLE)
        create_table(IDEMPOTENCY_TABLE)
        yield


@pytest.fixture
def session(tables):
    """A seeded session. Call it to read the items, by sort key."""
    write_items(get_table(), pune_coldwave.build(SID, utc_now()))
    return lambda: {item["SK"]: item for item in load_session(get_table(), SID)}
