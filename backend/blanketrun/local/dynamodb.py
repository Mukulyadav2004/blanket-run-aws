"""In-process DynamoDB (moto) with the deployed table definitions."""

import threading

import boto3
from moto import mock_aws
from moto.core.botocore_stubber import BotocoreStubber

from blanketrun.common.topology import IDEMPOTENCY_TABLE, MAIN_TABLE, TableDef

aws_lock = threading.RLock()  # hold it to make several AWS calls without others in between
_original_call = BotocoreStubber.__call__


def _serialized_call(self, *args, **kwargs):
    with aws_lock:
        return _original_call(self, *args, **kwargs)


class LocalDynamoDB:
    """moto rolls back a cancelled transaction by restoring a copy of the whole table. With threads,
    that would erase commits made in between, so every AWS call runs under one lock. Each call is
    then atomic, and a TransactionConflict can never happen here.
    """

    def __init__(self):
        self._mock = mock_aws()

    def start(self) -> None:
        BotocoreStubber.__call__ = _serialized_call
        self._mock.start()
        for table in (MAIN_TABLE, IDEMPOTENCY_TABLE):
            create_table(table)

    def stop(self) -> None:
        self._mock.stop()
        BotocoreStubber.__call__ = _original_call


def create_table(table: TableDef) -> None:
    client = boto3.client("dynamodb")
    keys = [(table.partition_key, "HASH")]
    if table.sort_key:
        keys.append((table.sort_key, "RANGE"))
    extra = {}
    if table.stream:
        extra["StreamSpecification"] = {"StreamEnabled": True, "StreamViewType": table.stream}
    client.create_table(
        TableName=table.name,
        KeySchema=[{"AttributeName": name, "KeyType": kind} for name, kind in keys],
        AttributeDefinitions=[{"AttributeName": name, "AttributeType": "S"} for name, _ in keys],
        BillingMode="PAY_PER_REQUEST",
        **extra,
    )
    client.update_time_to_live(
        TableName=table.name,
        TimeToLiveSpecification={"Enabled": True, "AttributeName": table.ttl_attribute},
    )
