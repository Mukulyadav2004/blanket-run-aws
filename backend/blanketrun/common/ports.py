"""Other services that the functions set in motion. Local mode replaces these functions with in-process ones."""

import json
import os
import urllib.request
from functools import cache

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.exceptions import ClientError

from blanketrun.common.topology import EVENTS_NAMESPACE

PUBLISH_TIMEOUT_S = 2  # pages poll as well, so a slow event is not worth waiting for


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


def publish(sid: str) -> None:
    """Tell open pages that their board changed, over AppSync Events. Without an events API, pages poll.

    The event carries no data. A page answers it by reading the board, so it can never show something unconfirmed.
    """
    host = os.environ.get("EVENTS_HOST")
    if not host:
        return
    body = json.dumps({"channel": f"/{EVENTS_NAMESPACE}/{sid}", "events": [json.dumps({"changed": True})]})
    request = AWSRequest("POST", f"https://{host}/event", {"content-type": "application/json"}, body)
    credentials = boto3.Session().get_credentials().get_frozen_credentials()
    SigV4Auth(credentials, "appsync", os.environ["AWS_REGION"]).add_auth(request)
    signed = urllib.request.Request(request.url, body.encode(), dict(request.headers), method="POST")
    with urllib.request.urlopen(signed, timeout=PUBLISH_TIMEOUT_S) as response:
        if failed := json.load(response).get("failed"):
            raise RuntimeError(f"AppSync refused the event: {failed}")
