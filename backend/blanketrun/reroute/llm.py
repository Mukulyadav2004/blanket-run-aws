"""The language model behind the wording. The environment variable LLM_PROVIDER picks it.

  bedrock  Amazon Nova Lite
  groq     an open model on Groq's OpenAI-compatible API
  none     no model at all

Strands is imported where it is used, because it is slow to load and not needed when AI is off.
"""

import os
from functools import cache

from aws_lambda_powertools.utilities import parameters

from blanketrun.common.topology import BEDROCK_REGION, GROQ_KEY_PARAMETER, GROQ_MODEL, NOVA_MODEL

GROQ_URL = "https://api.groq.com/openai/v1"
# Provider -> the decision_source of a proposal it worded.
SOURCES = {"bedrock": "BEDROCK_NOVA", "groq": "GROQ"}
CONNECT_SECONDS, READ_SECONDS = 3, 8


def provider() -> str:
    return os.environ.get("LLM_PROVIDER") or "none"


def make_model():
    """Return the Strands model to use. Raises if there is none, or if its key cannot be read."""
    match provider():
        case "bedrock":
            return _nova()
        case "groq":
            return _groq()
        case other:
            raise ValueError(f"LLM_PROVIDER {other} has no model")


def _nova():
    from botocore.config import Config
    from strands.models import BedrockModel

    return BedrockModel(
        model_id=NOVA_MODEL,
        region_name=os.environ.get("BEDROCK_REGION") or BEDROCK_REGION,
        streaming=False,
        boto_client_config=Config(
            connect_timeout=CONNECT_SECONDS, read_timeout=READ_SECONDS, retries={"max_attempts": 1}
        ),
    )


def _groq():
    from openai import Timeout
    from strands.models.openai import OpenAIModel

    model = os.environ.get("LLM_MODEL") or GROQ_MODEL
    # These models think before they answer. This choice is small, and the time is short.
    params = {"reasoning_effort": "low"} if model.startswith("openai/gpt-oss") else {}
    return OpenAIModel(
        client_args={
            "api_key": _groq_key(),
            "base_url": GROQ_URL,
            "timeout": Timeout(READ_SECONDS, connect=CONNECT_SECONDS),
            "max_retries": 1,
        },
        model_id=model,
        params=params,
        stream=False,
    )


@cache
def _groq_key() -> str:
    """Read the key once per Lambda instance. A failed read is not remembered. Never log what this returns."""
    key = parameters.get_parameter(GROQ_KEY_PARAMETER, decrypt=True).strip()  # a pasted key may end in a newline
    if not key:
        raise ValueError(f"{GROQ_KEY_PARAMETER} is empty")
    return key
