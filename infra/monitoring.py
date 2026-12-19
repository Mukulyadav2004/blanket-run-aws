"""What the operator sees: one dashboard, and alarms that email the coordinator's topic."""

from aws_cdk import Duration
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_cloudwatch as cloudwatch
from aws_cdk import aws_cloudwatch_actions as actions
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from constructs import Construct

NAMESPACE, SERVICE = "BlanketRun", "blanketrun"  # as Powertools writes them
PERIOD = Duration.minutes(5)
IGNORE = cloudwatch.TreatMissingData.NOT_BREACHING


class Monitoring(Construct):
    def __init__(
        self,
        scope: Construct,
        id: str,
        *,
        http_api: apigw.HttpApi,
        functions: dict[str, lambda_.Function],
        dead_letters: dict[str, sqs.Queue],
        lease_workflow: sfn.StateMachine,
        alerts: sns.Topic,
    ) -> None:
        super().__init__(scope, id)
        self._action = actions.SnsAction(alerts)
        alarms = self._alarms(dead_letters, lease_workflow)

        def graph(title: str, *metrics: cloudwatch.IMetric, unit: str = "Count") -> cloudwatch.GraphWidget:
            axis = cloudwatch.YAxisProps(label=unit, min=0, show_units=False)
            return cloudwatch.GraphWidget(title=title, left=list(metrics), left_y_axis=axis, width=12)

        by_function = {"period": PERIOD}
        cloudwatch.Dashboard(
            self,
            "Dashboard",
            dashboard_name="BlanketRun",
            default_interval=Duration.hours(3),
            widgets=[
                [cloudwatch.AlarmStatusWidget(title="Alarms", alarms=alarms, width=24)],
                [
                    graph(
                        "Claims",
                        _count("ClaimCommitted", "Committed"),
                        _count("ClaimOutOfStock", "Refused: out of stock"),
                        _count("ClaimConflictRetry", "Conflicts retried"),
                        _count("ClaimContention503", "Gave up: too busy"),
                    ),
                    graph("Claim latency", _latency("p50"), _latency("p95"), unit="ms"),
                ],
                [
                    graph(
                        "Deadlines",
                        _count("LeaseExpired", "Pickups expired"),
                        _count("DeliveryOverdue", "Deliveries late"),
                        _count("LeaseFailed", "Timers failed"),
                    ),
                    graph(
                        "Reroutes proposed",
                        _count("RerouteProposed", "Written by Nova AI", decision_source="BEDROCK_NOVA"),
                        _count("RerouteProposed", "Written by AI (Llama on Groq)", decision_source="GROQ_LLAMA"),
                        _count("RerouteProposed", "Standard message", decision_source="DETERMINISTIC_FALLBACK"),
                    ),
                ],
                [
                    graph(
                        "API",
                        http_api.metric_count(period=PERIOD, statistic="Sum", label="Requests"),
                        http_api.metric_client_error(period=PERIOD, statistic="Sum", label="4xx"),
                        http_api.metric_server_error(period=PERIOD, statistic="Sum", label="5xx"),
                    ),
                    graph("Lambda errors", *(f.metric_errors(label=n, **by_function) for n, f in functions.items())),
                ],
                [
                    graph("Dead letters", *(_waiting(queue, name) for name, queue in dead_letters.items())),
                    graph(
                        "Weather and emails",
                        _count("WeatherUpdated", "Forecasts stored"),
                        _count("WeatherFailed", "Forecasts failed"),
                        _count("AlertSent", "Emails sent"),
                        _count("AlertFailed", "Emails failed"),
                    ),
                ],
            ],
        )

    def _alarms(self, dead_letters: dict[str, sqs.Queue], lease_workflow: sfn.StateMachine) -> list[cloudwatch.Alarm]:
        alarms = [
            self._alarm(
                f"{name}DeadLetters",
                f"{name} gave up on an event. It waits in the dead-letter queue for someone to look at it.",
                _waiting(queue, name),
                missing=IGNORE,
            )
            for name, queue in dead_letters.items()
        ]
        alarms.append(
            self._alarm(
                "LeaseWorkflowFailed",
                "A claim's timer failed, so its stock may stay reserved.",
                lease_workflow.metric_failed(period=PERIOD, statistic="Sum"),
                missing=IGNORE,
            )
        )
        alarms.append(
            self._alarm(
                "WeatherMissing",
                "No forecast was stored for an hour, so Code Frost is off or about to be.",
                _count("WeatherUpdated", "Forecasts stored", period=Duration.hours(1)),
                below=True,
                # A schedule that stopped sends no data at all. That is the failure to catch.
                missing=cloudwatch.TreatMissingData.BREACHING,
            )
        )
        return alarms

    def _alarm(
        self,
        name: str,
        description: str,
        metric: cloudwatch.IMetric,
        *,
        missing: cloudwatch.TreatMissingData,
        below: bool = False,
    ) -> cloudwatch.Alarm:
        """Goes off at one or more, or with below=True when there is not even one."""
        comparison = cloudwatch.ComparisonOperator
        alarm = cloudwatch.Alarm(
            self,
            name,
            alarm_description=description,
            metric=metric,
            threshold=1,
            evaluation_periods=1,
            comparison_operator=(
                comparison.LESS_THAN_THRESHOLD if below else comparison.GREATER_THAN_OR_EQUAL_TO_THRESHOLD
            ),
            treat_missing_data=missing,
        )
        alarm.add_alarm_action(self._action)
        return alarm


def _metric(name: str, label: str, statistic: str, period: Duration, **dimensions: str) -> cloudwatch.Metric:
    return cloudwatch.Metric(
        namespace=NAMESPACE,
        metric_name=name,
        dimensions_map={"service": SERVICE, **dimensions},
        statistic=statistic,
        period=period,
        label=label,
    )


def _count(name: str, label: str, period: Duration = PERIOD, **dimensions: str) -> cloudwatch.Metric:
    return _metric(name, label, "Sum", period, **dimensions)


def _latency(percentile: str) -> cloudwatch.Metric:
    return _metric("ClaimLatencyMs", percentile, percentile, PERIOD)


def _waiting(queue: sqs.Queue, name: str) -> cloudwatch.Metric:
    return queue.metric_approximate_number_of_messages_visible(period=PERIOD, statistic="Maximum", label=name)
