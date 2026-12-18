"""Business metrics. Powertools' metric set is not thread-safe, and the storm records from many threads."""

import threading

from aws_lambda_powertools import Metrics
from aws_lambda_powertools.metrics import MetricUnit

metrics = Metrics(namespace="BlanketRun")
_lock = threading.Lock()


def count(name: str, value: int = 1) -> None:
    with _lock:
        metrics.add_metric(name=name, unit=MetricUnit.Count, value=value)


def milliseconds(name: str, value: float) -> None:
    with _lock:
        metrics.add_metric(name=name, unit=MetricUnit.Milliseconds, value=value)
