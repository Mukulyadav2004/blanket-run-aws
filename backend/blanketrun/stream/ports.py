"""What the router sets in motion. Local mode replaces these functions with in-process ones."""

import json
import os
from functools import cache

import boto3
from aws_lambda_powertools import Logger
from botocore.exceptions import ClientError

logger = Logger()


@cache
def _client(service: str):
    return boto3.client(service)


def start_lease(name: str, workflow_input: dict) -> bool:
    """Start the lease workflow. Return False if this name was started before."""
    try:
        _client("stepfunctions").start_execution(
            stateMachineArn=os.environ["LEASE_STATE_MACHINE_ARN"], name=name, input=json.dumps(workflow_input)
        )
    except ClientError as error:
        if error.response["Error"]["Code"] != "ExecutionAlreadyExists":
            raise
        return False
    return True


def start_reconcile(event: dict) -> None:
    """Invoke ReconcilerFn without waiting for it."""
    function = os.environ.get("RECONCILER_FUNCTION")
    if not function:  # until T14 deploys it
        logger.warning("Surplus found, but there is no reconciler yet", extra={"event": event})
        return
    _client("lambda").invoke(FunctionName=function, InvocationType="Event", Payload=json.dumps(event))


def publish(sid: str, entity_type: str, sk: str) -> None:
    """Tell open pages that something changed. Until T23 they only poll, so there is nothing to do."""
