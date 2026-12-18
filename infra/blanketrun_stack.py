from pathlib import Path

from aws_cdk import CfnOutput, Duration, RemovalPolicy, Stack
from aws_cdk import aws_apigatewayv2 as apigw
from aws_cdk import aws_dynamodb as dynamodb
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_logs as logs
from aws_cdk.aws_apigatewayv2_integrations import HttpLambdaIntegration
from constructs import Construct

CORE_BUILD = Path(__file__).resolve().parent.parent / "build" / "core"


class BlanketRunStack(Stack):
    def __init__(self, scope: Construct, id: str, *, code_path: str = str(CORE_BUILD), **kwargs) -> None:
        super().__init__(scope, id, **kwargs)

        table = dynamodb.Table(
            self,
            "BlanketRunTable",
            table_name="BlanketRunTable",
            partition_key=dynamodb.Attribute(name="PK", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="SK", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            stream=dynamodb.StreamViewType.NEW_AND_OLD_IMAGES,
            time_to_live_attribute="ttl",
            removal_policy=RemovalPolicy.DESTROY,
        )
        idempotency_table = dynamodb.Table(
            self,
            "BlanketRunIdempotency",
            table_name="BlanketRunIdempotency",
            partition_key=dynamodb.Attribute(name="id", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            time_to_live_attribute="expiration",
            removal_policy=RemovalPolicy.DESTROY,
        )

        api_fn = lambda_.Function(
            self,
            "ApiFn",
            runtime=lambda_.Runtime.PYTHON_3_12,
            architecture=lambda_.Architecture.ARM_64,
            handler="blanketrun.api.handler.handler",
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
                allow_origins=["http://localhost:5173"],
                allow_methods=[apigw.CorsHttpMethod.GET, apigw.CorsHttpMethod.POST],
                allow_headers=["content-type", "idempotency-key", "x-actor"],
            ),
        )
        http_api.add_stage(
            "DefaultStage",
            stage_name="$default",
            auto_deploy=True,
            throttle=apigw.ThrottleSettings(rate_limit=20, burst_limit=40),
        )
        integration = HttpLambdaIntegration("ApiIntegration", api_fn)
        http_api.add_routes(path="/sessions", methods=[apigw.HttpMethod.POST], integration=integration)
        http_api.add_routes(
            path="/sessions/{sid}/board", methods=[apigw.HttpMethod.GET], integration=integration
        )

        # api_endpoint has no trailing slash, so "$ApiUrl/sessions" is a valid URL.
        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "TableName", value=table.table_name)
