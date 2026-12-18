"""Stands in for the DynamoDB stream event source mapping."""

import logging
import threading
from collections.abc import Callable

import boto3

from blanketrun.common.topology import STREAM_BATCH_SIZE, STREAM_ENTITY_TYPES, STREAM_RETRIES
from blanketrun.local.dynamodb import aws_lock

logger = logging.getLogger(__name__)

POLL_SECONDS = 0.5
MAX_ATTEMPTS = 1 + STREAM_RETRIES


class StreamPoller:
    def __init__(self, table_name: str, handler: Callable[[dict], dict | None]):
        self._table_name = table_name
        self._handler = handler
        self._position: str | None = None  # sequence number of the last handled record
        self._attempts = 0
        self._stopping = threading.Event()
        self._thread = threading.Thread(target=self._run, name="stream-poller", daemon=True)

    def start(self) -> None:
        self.connect()
        self._thread.start()

    def connect(self) -> None:
        self._client = boto3.client("dynamodbstreams")
        self._arn = boto3.client("dynamodb").describe_table(TableName=self._table_name)["Table"]["LatestStreamArn"]
        [shard] = self._client.describe_stream(StreamArn=self._arn)["StreamDescription"]["Shards"]
        self._shard_id = shard["ShardId"]

    def stop(self) -> None:
        self._stopping.set()
        self._thread.join()

    def _run(self) -> None:
        while not self._stopping.wait(POLL_SECONDS):
            try:
                while self._deliver_batch():
                    pass
            except Exception:
                logger.exception("Stream poll failed")

    def _read(self) -> list[dict]:
        # A new iterator every time: moto's iterators go stale when a transaction is rolled back.
        start = (
            {"ShardIteratorType": "AFTER_SEQUENCE_NUMBER", "SequenceNumber": self._position}
            if self._position
            else {"ShardIteratorType": "TRIM_HORIZON"}
        )
        # In one go: a transaction that failed in between would leave its discarded writes in the iterator.
        with aws_lock:
            iterator = self._client.get_shard_iterator(StreamArn=self._arn, ShardId=self._shard_id, **start)
            page = self._client.get_records(ShardIterator=iterator["ShardIterator"], Limit=STREAM_BATCH_SIZE)
        return page["Records"]

    def _deliver_batch(self) -> bool:
        """Hand one batch to the handler. Return True if more records may be ready now."""
        batch = self._read()
        if not batch:
            return False
        records = [record for record in batch if _passes_filter(record)]
        if not records:
            self._advance(batch[-1]["dynamodb"]["SequenceNumber"])
            return True
        sequence = [r["dynamodb"]["SequenceNumber"] for r in records]
        try:
            response = self._handler({"Records": [_lambda_record(r, self._arn) for r in records]}) or {}
            failed = {f["itemIdentifier"] for f in response.get("batchItemFailures", [])}
        except Exception:
            logger.exception("Stream handler failed")
            failed = {sequence[0]}

        first_failure = next((i for i, number in enumerate(sequence) if number in failed), None)
        if first_failure is None:
            self._advance(batch[-1]["dynamodb"]["SequenceNumber"])
            return True
        if first_failure > 0:  # everything before the failure is done; retry from there
            self._advance(sequence[first_failure - 1])
        self._attempts += 1
        if self._attempts >= MAX_ATTEMPTS:
            logger.error("Dropping stream record %s (the deployed stack sends it to the DLQ)", sequence[first_failure])
            self._advance(sequence[first_failure])
        return False

    def _advance(self, position: str) -> None:
        self._position = position
        self._attempts = 0


def _passes_filter(record: dict) -> bool:
    """The filter of the deployed event source mapping. Deletions have no NewImage."""
    entity_type = record["dynamodb"].get("NewImage", {}).get("entity_type", {}).get("S")
    return entity_type in STREAM_ENTITY_TYPES


def _lambda_record(record: dict, stream_arn: str) -> dict:
    """boto3 parses the creation time into a datetime; Lambda events carry epoch seconds."""
    change = dict(record["dynamodb"])
    change["ApproximateCreationDateTime"] = change["ApproximateCreationDateTime"].timestamp()
    return {**record, "dynamodb": change, "eventSourceARN": stream_arn}
