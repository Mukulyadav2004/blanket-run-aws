"""Other services that the functions set in motion. Local mode replaces these functions with in-process ones."""

import json
import os
from functools import cache

import boto3
from botocore.exceptions import ClientError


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
    _client("lambda").invoke(
        FunctionName=os.environ["RECONCILER_FUNCTION"], InvocationType="Event", Payload=json.dumps(event)
    )


def alert(subject: str, message: str) -> None:
    """Email the coordinator."""
    _client("sns").publish(TopicArn=os.environ["ALERT_TOPIC_ARN"], Subject=subject, Message=message)


def publish(sid: str, entity_type: str, sk: str) -> None:
    """Tell open pages that something changed. Until T23 they only poll, so there is nothing to do."""
