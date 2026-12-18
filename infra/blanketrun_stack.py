import sys
from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from constructs import Construct

ROOT = Path(__file__).resolve().parent.parent
CORE_BUILD = ROOT / "build" / "core"
sys.path.insert(0, str(ROOT / "backend"))

from blanketrun.common.topology import (  # noqa: E402
    CORS_EXPOSE_HEADERS,
    CORS_HEADERS,
    CORS_ORIGINS,
    HTTP_FUNCTIONS,
    IDEMPOTENCY_TABLE,
    MAIN_TABLE,
    ROUTES,
    TableDef,
)


class BlanketRunStack(Stack):
    def __init__(self, scope: Construct, id: str, *, code_path: str = str(CORE_BUILD), **kwargs) -> None:
        super().__init__(scope, id, **kwargs)

        table = self._table(MAIN_TABLE)
        idempotency_table = self._table(IDEMPOTENCY_TABLE)

        api_fn = lambda_.Function(
            self,
            "ApiFn",
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler=HTTP_FUNCTIONS["ApiFn"],
            code=lambda_.Code.from_asset(code_path),
            memory_size=512,
            timeout=Duration.seconds(15),
            tracing=lambda_.Tracing.ACTIVE,
            log_group=logs.LogGroup(
                self,
                "ApiFnLogs",
                retention=logs.RetentionDays.ONE_WEEK,
                removal_policy=RemovalPolicy.DESTROY,
            ),
            environment={
                "TABLE_NAME": table.table_name,
                "IDEMPOTENCY_TABLE": idempotency_table.table_name,
                "POWERTOOLS_SERVICE_NAME": "blanketrun",
                "LOG_LEVEL": "INFO",
            },
        )
        table.grant_read_write_data(api_fn)
        idempotency_table.grant_read_write_data(api_fn)

        http_api = apigw.HttpApi(
            self,
            "HttpApi",
            create_default_stage=False,  # added below, with throttling
            cors_preflight=apigw.CorsPreflightOptions(
                allow_origins=CORS_ORIGINS,
                allow_methods=sorted({apigw.CorsHttpMethod[route.method] for route in ROUTES}, key=str),
                allow_headers=CORS_HEADERS,
                expose_headers=CORS_EXPOSE_HEADERS,
            ),
        )
        http_api.add_stage(
            "DefaultStage",
            stage_name="$default",
            auto_deploy=True,
            throttle=apigw.ThrottleSettings(rate_limit=20, burst_limit=40),
        )
        integrations = {"ApiFn": HttpLambdaIntegration("ApiIntegration", api_fn)}
        for route in ROUTES:
            http_api.add_routes(
                path=route.path,
                methods=[apigw.HttpMethod[route.method]],
                integration=integrations[route.function],
            )

        # api_endpoint has no trailing slash, so "$ApiUrl/sessions" is a valid URL.
        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "TableName", value=table.table_name)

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
