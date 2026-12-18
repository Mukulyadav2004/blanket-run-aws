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
