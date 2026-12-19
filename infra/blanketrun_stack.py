import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from aws_cdk import ArnFormat, CfnOutput, Duration, Expiration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_appsync as appsync
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_lambda_destinations as destinations
from aws_cdk import aws_lambda_event_sources as event_sources
from aws_cdk import aws_logs as logs
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as scheduler_targets
from aws_cdk import aws_sns as sns
from aws_cdk import aws_sns_subscriptions as subscriptions
from aws_cdk import aws_sqs as sqs
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from constructs import Construct

from monitoring import Monitoring

ROOT = Path(__file__).resolve().parent.parent
CORE_BUILD = ROOT / "build" / "core"
AI_BUILD = ROOT / "build" / "ai"
# AppSync keys live for a year at most. Synth fails once this date is near; then pick a later one.
EVENTS_KEY_EXPIRES = datetime(2027, 6, 30, tzinfo=UTC)
sys.path.insert(0, str(ROOT / "backend"))

from blanketrun.common.topology import (  # noqa: E402
    AI_PARAMETER,
    BEDROCK_REGION,
    CORS_EXPOSE_HEADERS,
    CORS_HEADERS,
    CORS_ORIGINS,
    DEFAULT_THROTTLE,
    EVENTS_NAMESPACE,
    GROQ_KEY_PARAMETER,
    GROQ_MODEL,
    HTTP_FUNCTIONS,
    IDEMPOTENCY_TABLE,
    LEASE_HANDLER,
    MAIN_TABLE,
    NOVA_MODEL,
    RECONCILER_HANDLER,
    ROUTES,
    STREAM_BATCH_SIZE,
    STREAM_ENTITY_TYPES,
    STREAM_HANDLER,
    STREAM_RETRIES,
    WEATHER_EVERY_MINUTES,
    WEATHER_HANDLER,
    TableDef,
)


class BlanketRunStack(Stack):
    def __init__(
        self,
        scope: Construct,
        id: str,
        *,
        code_path: str = str(CORE_BUILD),
        ai_code_path: str = str(AI_BUILD),
        **kwargs,
    ) -> None:
        super().__init__(scope, id, **kwargs)

        table = self._table(MAIN_TABLE)
        idempotency_table = self._table(IDEMPOTENCY_TABLE)

        self._dead_letters: dict[str, sqs.Queue] = {}  # by what feeds them
        self._environment = {
            "TABLE_NAME": table.table_name,
            "IDEMPOTENCY_TABLE": idempotency_table.table_name,
            "POWERTOOLS_SERVICE_NAME": "blanketrun",
            "LOG_LEVEL": "INFO",
        }
        self._code = lambda_.Code.from_asset(code_path)
        self._ai_code = lambda_.Code.from_asset(ai_code_path)
        http_functions = {
            "ApiFn": self._function("ApiFn", HTTP_FUNCTIONS["ApiFn"], memory_mb=512, timeout_s=15),
            # 1769 MB is one full vCPU, for the storm's threads. API Gateway gives up after 30 s.
            "StormFn": self._function("StormFn", HTTP_FUNCTIONS["StormFn"], memory_mb=1769, timeout_s=28),
        }
        for function in http_functions.values():
            table.grant_read_write_data(function)
            idempotency_table.grant_read_write_data(function)

        lease_fn = self._function("LeaseFn", LEASE_HANDLER, memory_mb=256, timeout_s=15)
        table.grant_read_write_data(lease_fn)
        reconciler_fn = self._reconciler(table)
        # Accepting a reroute whose target filled up looks for another one.
        self._let_start(http_functions["ApiFn"], reconciler_fn)
        alerts = self._alerts()
        for function in (lease_fn, reconciler_fn):
            function.add_environment("ALERT_TOPIC_ARN", alerts.topic_arn)
            alerts.grant_publish(function)
        lease_workflow = self._lease_workflow(lease_fn)
        router_fn = self._stream_router(table, lease_workflow, reconciler_fn)
        self._events(router_fn)
        weather_fn = self._weather(table)

        http_api = apigw.HttpApi(
            self,
            "HttpApi",
            create_default_stage=False,  # added below, with throttling
            cors_preflight=apigw.CorsPreflightOptions(
                allow_origins=self._origins(),
                allow_methods=sorted({apigw.CorsHttpMethod[route.method] for route in ROUTES}, key=str),
                allow_headers=CORS_HEADERS,
                expose_headers=CORS_EXPOSE_HEADERS,
                max_age=Duration.minutes(10),
            ),
        )
        stage = http_api.add_stage(
            "DefaultStage",
            stage_name="$default",
            auto_deploy=True,
            throttle=apigw.ThrottleSettings(rate_limit=DEFAULT_THROTTLE[0], burst_limit=DEFAULT_THROTTLE[1]),
        )
        integrations = {
            name: HttpLambdaIntegration(f"{name}Integration", function) for name, function in http_functions.items()
        }
        route_settings = {}
        for route in ROUTES:
            added = http_api.add_routes(
                path=route.path,
                methods=[apigw.HttpMethod[route.method]],
                integration=integrations[route.function],
            )
            if route.throttle:
                rate, burst = route.throttle
                key = f"{route.method} {route.path}"
                route_settings[key] = {"ThrottlingRateLimit": rate, "ThrottlingBurstLimit": burst}
                stage.node.add_dependency(*added)  # route settings need the route to exist
        stage.node.default_child.route_settings = route_settings

        Monitoring(
            self,
            "Monitoring",
            http_api=http_api,
            functions={
                **http_functions,
                "LeaseFn": lease_fn,
                "ReconcilerFn": reconciler_fn,
                "StreamRouterFn": router_fn,
                "WeatherFn": weather_fn,
            },
            dead_letters=self._dead_letters,
            lease_workflow=lease_workflow,
            alerts=alerts,
        )

        # api_endpoint has no trailing slash, so "$ApiUrl/sessions" is a valid URL.
        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "TableName", value=table.table_name)

    def _origins(self) -> list[str]:
        """Where the web app may run. The context value webOrigin is the address of the deployed one."""
        origin = (self.node.try_get_context("webOrigin") or "").rstrip("/")  # browsers send it without the slash
        if not origin:
            return CORS_ORIGINS
        if not re.fullmatch(r"https?://[^/\s]+", origin):
            raise ValueError(f"webOrigin must look like https://example.org, not {origin}")
        return [*CORS_ORIGINS, origin]

    def _weather(self, table: dynamodb.Table) -> lambda_.Function:
        # Long enough for two tries at the forecast.
        weather_fn = self._function("WeatherFn", WEATHER_HANDLER, memory_mb=256, timeout_s=20)
        table.grant(weather_fn, "dynamodb:PutItem")
        scheduler.Schedule(
            self,
            "WeatherSchedule",
            schedule=scheduler.ScheduleExpression.rate(Duration.minutes(WEATHER_EVERY_MINUTES)),
            target=scheduler_targets.LambdaInvoke(
                weather_fn, retry_attempts=2, dead_letter_queue=self._dead_letter_queue("WeatherSchedule")
            ),
        )
        return weather_fn

    def _dead_letter_queue(self, source: str) -> sqs.Queue:
        """Keeps what could not be handled. Every queue made here gets an alarm."""
        queue = sqs.Queue(self, f"{source}Dlq", retention_period=Duration.days(14), enforce_ssl=True)
        self._dead_letters[source] = queue
        return queue

    def _events(self, router_fn: lambda_.Function) -> None:
        """Live updates for open pages. Only the stream router may publish.

        The API key ends up in the web app, so it is public. All it allows is to hear that a board changed.
        """
        key, iam_role = appsync.AppSyncAuthorizationType.API_KEY, appsync.AppSyncAuthorizationType.IAM
        api = appsync.EventApi(
            self,
            "Events",
            api_name="BlanketRunEvents",
            authorization_config=appsync.EventApiAuthConfig(
                auth_providers=[
                    appsync.AppSyncAuthProvider(
                        authorization_type=key,
                        api_key_config=appsync.AppSyncApiKeyConfig(
                            name="web", expires=Expiration.at_date(EVENTS_KEY_EXPIRES)
                        ),
                    ),
                    appsync.AppSyncAuthProvider(authorization_type=iam_role),
                ],
                connection_auth_mode_types=[key],
                default_publish_auth_mode_types=[iam_role],
                default_subscribe_auth_mode_types=[key],
            ),
        )
        api.add_channel_namespace(EVENTS_NAMESPACE).grant_publish(router_fn)
        router_fn.add_environment("EVENTS_HOST", api.http_dns)
        CfnOutput(self, "EventsUrl", value=f"https://{api.http_dns}/event", description="VITE_EVENTS_URL")
        CfnOutput(self, "EventsKey", value=api.api_keys["web"].attr_api_key, description="VITE_EVENTS_KEY")

    def _alerts(self) -> sns.Topic:
        """Emails for the coordinator. The address is given at deploy time, so it never enters the repo."""
        topic = sns.Topic(self, "Alerts", display_name="Blanket Run", enforce_ssl=True)
        # enforce_ssl gives the topic a policy of its own, which drops the default that lets alarms in.
        topic.add_to_resource_policy(
            iam.PolicyStatement(
                principals=[iam.ServicePrincipal("cloudwatch.amazonaws.com")],
                actions=["sns:Publish"],
                resources=[topic.topic_arn],
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            )
        )
        if address := self.node.try_get_context("alertEmail"):
            topic.add_subscription(subscriptions.EmailSubscription(address))
        return topic

    @staticmethod
    def _let_start(function: lambda_.Function, reconciler_fn: lambda_.Function) -> None:
        function.add_environment("RECONCILER_FUNCTION", reconciler_fn.function_name)
        reconciler_fn.grant_invoke(function)

    def _reconciler(self, table: dynamodb.Table) -> lambda_.Function:
        reconciler_fn = self._function(
            "ReconcilerFn", RECONCILER_HANDLER, memory_mb=1024, timeout_s=30, code=self._ai_code
        )
        self._allow_ai(reconciler_fn)
        table.grant(reconciler_fn, "dynamodb:Query", "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem")
        dead_letters = self._dead_letter_queue("Reconciler")
        reconciler_fn.configure_async_invoke(
            retry_attempts=2, on_failure=destinations.SqsDestination(dead_letters)
        )
        return reconciler_fn

    def _allow_ai(self, reconciler_fn: lambda_.Function) -> None:
        """Let the reconciler use one language model, and read the operator's kill switch.

        The context value llmProvider picks the model: groq (the default), bedrock or none.
        """

        def allow(action: str, resource: str, **conditions: dict[str, str]) -> None:
            reconciler_fn.add_to_role_policy(
                iam.PolicyStatement(actions=[action], resources=[resource], conditions=conditions or None)
            )

        def parameter_arn(name: str) -> str:
            return self.format_arn(
                service="ssm",
                resource="parameter",
                resource_name=name.removeprefix("/"),
                arn_format=ArnFormat.SLASH_RESOURCE_NAME,
            )

        provider = self.node.try_get_context("llmProvider") or "groq"
        if provider == "groq":
            # The operator stores the key. The stack only knows its name.
            key = parameter_arn(GROQ_KEY_PARAMETER)
            allow("ssm:GetParameter", key)
            # IAM cannot name the AWS-managed key by its alias, so this limits what may be decrypted instead.
            allow(
                "kms:Decrypt",
                self.format_arn(service="kms", resource="key", resource_name="*"),
                StringEquals={
                    "kms:ViaService": f"ssm.{self.region}.amazonaws.com",
                    "kms:EncryptionContext:PARAMETER_ARN": key,
                },
            )
            reconciler_fn.add_environment("LLM_MODEL", self.node.try_get_context("llmModel") or GROQ_MODEL)
        elif provider == "bedrock":
            allow("bedrock:InvokeModel", f"arn:aws:bedrock:{BEDROCK_REGION}::foundation-model/{NOVA_MODEL}")
            reconciler_fn.add_environment("BEDROCK_REGION", BEDROCK_REGION)
        elif provider != "none":
            raise ValueError(f"llmProvider must be groq, bedrock or none, not {provider}")

        # The stack does not create the kill switch, so a deploy can never switch AI back on.
        allow("ssm:GetParameter", parameter_arn(AI_PARAMETER))
        available = str(self.node.try_get_context("aiAvailable")).lower()  # a string from -c, or a JSON boolean
        if available not in ("true", "false", "none"):
            raise ValueError(f"aiAvailable must be true or false, not {available}")
        for name, value in {
            "AI_AVAILABLE": "false" if available == "false" else "true",
            "AI_PARAMETER": AI_PARAMETER,
            "LLM_PROVIDER": provider,
        }.items():
            reconciler_fn.add_environment(name, value)

    def _stream_router(
        self, table: dynamodb.Table, lease_workflow: sfn.StateMachine, reconciler_fn: lambda_.Function
    ) -> lambda_.Function:
        router_fn = self._function("StreamRouterFn", STREAM_HANDLER, memory_mb=512, timeout_s=30)
        router_fn.add_environment("LEASE_STATE_MACHINE_ARN", lease_workflow.state_machine_arn)
        lease_workflow.grant_start_execution(router_fn)
        table.grant(router_fn, "dynamodb:Query")  # to find surplus elsewhere when a shelter can take more
        self._let_start(router_fn, reconciler_fn)
        dead_letters = self._dead_letter_queue("StreamRouter")
        router_fn.add_event_source(
            event_sources.DynamoEventSource(
                table,
                starting_position=lambda_.StartingPosition.TRIM_HORIZON,
                batch_size=STREAM_BATCH_SIZE,
                retry_attempts=STREAM_RETRIES,
                bisect_batch_on_error=True,
                report_batch_item_failures=True,
                on_failure=event_sources.SqsDlq(dead_letters),
                filters=[
                    lambda_.FilterCriteria.filter(
                        {"dynamodb": {"NewImage": {"entity_type": {"S": lambda_.FilterRule.or_(*STREAM_ENTITY_TYPES)}}}}
                    )
                ],
            )
        )
        return router_fn

    def _lease_workflow(self, lease_fn: lambda_.Function) -> sfn.StateMachine:
        """Wait for each deadline of a claim, then let LeaseFn decide. Input: {sid, claim_id, lease_expires_at}."""

        def call(name: str, action: str, **payload) -> tasks.LambdaInvoke:
            task = tasks.LambdaInvoke(
                self,
                name,
                lambda_function=lease_fn,
                payload=sfn.TaskInput.from_object(
                    {
                        "action": action,
                        "sid": sfn.JsonPath.string_at("$.sid"),
                        "claim_id": sfn.JsonPath.string_at("$.claim_id"),
                        **payload,
                    }
                ),
                payload_response_only=True,
                result_path="$.result",
                retry_on_service_exceptions=False,  # the retry below covers everything
            )
            task.add_retry(errors=["States.ALL"], interval=Duration.seconds(2), max_attempts=3, backoff_rate=2)
            return task

        failsafe = call("Failsafe", "failsafe", error=sfn.JsonPath.object_at("$.error"))
        failsafe.next(sfn.Fail(self, "LeaseFailed", error="LeaseFailed", cause="A deadline could not be checked."))
        done = sfn.Succeed(self, "Done")

        check_delivery = call("CheckDelivery", "delivery_deadline")
        check_delivery.add_catch(failsafe, errors=["States.ALL"], result_path="$.error")
        wait_delivery = sfn.Wait(
            self, "WaitDeliveryDeadline", time=sfn.WaitTime.timestamp_path("$.result.delivery_due_at")
        )
        check_pickup = call("CheckPickup", "pickup_deadline")
        check_pickup.add_catch(failsafe, errors=["States.ALL"], result_path="$.error")
        after_pickup = (
            sfn.Choice(self, "AfterPickup")
            .when(
                sfn.Condition.string_equals("$.result.status", "PICKED_UP"),
                wait_delivery.next(check_delivery).next(done),
            )
            .otherwise(done)
        )
        wait_pickup = sfn.Wait(self, "WaitPickupDeadline", time=sfn.WaitTime.timestamp_path("$.lease_expires_at"))
        return sfn.StateMachine(
            self,
            "ClaimLease",
            state_machine_type=sfn.StateMachineType.STANDARD,
            definition_body=sfn.DefinitionBody.from_chainable(wait_pickup.next(check_pickup).next(after_pickup)),
            tracing_enabled=True,
        )

    def _function(
        self, name: str, handler: str, *, memory_mb: int, timeout_s: int, code: lambda_.Code | None = None
    ) -> lambda_.Function:
        return lambda_.Function(
            self,
            name,
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler=handler,
            code=code or self._code,
            memory_size=memory_mb,
            timeout=Duration.seconds(timeout_s),
            tracing=lambda_.Tracing.ACTIVE,
            log_group=logs.LogGroup(
                self,
                f"{name}Logs",
                retention=logs.RetentionDays.ONE_WEEK,
                removal_policy=RemovalPolicy.DESTROY,
            ),
            environment=self._environment,
        )

    def _table(self, table: TableDef) -> dynamodb.Table:
        def key(name: str) -> dynamodb.Attribute:
            return dynamodb.Attribute(name=name, type=dynamodb.AttributeType.STRING)

        return dynamodb.Table(
            self,
            table.name,
            table_name=table.name,
            partition_key=key(table.partition_key),
            sort_key=key(table.sort_key) if table.sort_key else None,
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            stream=dynamodb.StreamViewType[table.stream] if table.stream else None,
            time_to_live_attribute=table.ttl_attribute,
            removal_policy=RemovalPolicy.DESTROY,
        )
