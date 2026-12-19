import json
import os
import subprocess
import sys
from pathlib import Path

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from blanketrun_stack import BlanketRunStack

INFRA = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    # A stand-in asset, so the tests do not need `make build-lambda` first.
    code = tmp_path_factory.mktemp("core")
    (code / "placeholder.py").write_text("")
    stack = BlanketRunStack(cdk.App(), "BlanketRunStack", code_path=str(code), ai_code_path=str(code))
    return Template.from_stack(stack)


def test_lambdas_are_arm64_python312_with_bounded_timeout(template):
    functions = template.find_resources("AWS::Lambda::Function")
    assert functions
    for fn in functions.values():
        props = fn["Properties"]
        assert props["Architectures"] == ["arm64"]
        assert props["Runtime"] == "python3.12"
        assert props["Timeout"] <= 60


def test_storm_finishes_before_api_gateway_gives_up(template):
    template.has_resource_properties(
        "AWS::Lambda::Function", {"Handler": "blanketrun.storm.handler.handler", "Timeout": 28}
    )


def test_no_reserved_concurrency(template):
    for fn in template.find_resources("AWS::Lambda::Function").values():
        assert "ReservedConcurrentExecutions" not in fn["Properties"]


def test_main_table_has_stream_and_ttl(template):
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": "BlanketRunTable",
            "BillingMode": "PAY_PER_REQUEST",
            "StreamSpecification": {"StreamViewType": "NEW_AND_OLD_IMAGES"},
            "TimeToLiveSpecification": {"AttributeName": "ttl", "Enabled": True},
        },
    )


def test_tables_have_no_gsis(template):
    tables = template.find_resources("AWS::DynamoDB::Table")
    assert len(tables) == 2
    for table in tables.values():
        assert "GlobalSecondaryIndexes" not in table["Properties"]


def test_http_api_routes_and_throttling(template):
    routes = template.find_resources("AWS::ApiGatewayV2::Route").values()
    assert {r["Properties"]["RouteKey"] for r in routes} == {
        "POST /sessions",
        "GET /sessions/{sid}/board",
        "POST /sessions/{sid}/claims",
        "POST /sessions/{sid}/claims/{id}/pickup",
        "POST /sessions/{sid}/claims/{id}/deliver",
        "PUT /sessions/{sid}/shelters/{id}/needs/{sku}",
        "POST /sessions/{sid}/reroutes/{id}/accept",
        "POST /sessions/{sid}/reroutes/{id}/decline",
        "PUT /sessions/{sid}/demo/ai",
        "PUT /sessions/{sid}/demo/cold-wave",
        "POST /sessions/{sid}/demo/reset",
        "POST /sessions/{sid}/demo/storm",
        "POST /sessions/{sid}/demo/storm-hub",
    }
    template.has_resource_properties(
        "AWS::ApiGatewayV2::Stage",
        {
            "StageName": "$default",
            "DefaultRouteSettings": Match.object_like(
                {"ThrottlingRateLimit": 20, "ThrottlingBurstLimit": 40}
            ),
            "RouteSettings": {
                route: {"ThrottlingRateLimit": 1, "ThrottlingBurstLimit": 2}
                for route in (
                    "POST /sessions",
                    "POST /sessions/{sid}/demo/reset",
                    "POST /sessions/{sid}/demo/storm",
                    "POST /sessions/{sid}/demo/storm-hub",
                )
            },
        },
    )


def test_stream_router_mapping(template):
    [mapping] = template.find_resources("AWS::Lambda::EventSourceMapping").values()
    props = mapping["Properties"]
    assert props["BatchSize"] == 100
    assert props["MaximumRetryAttempts"] == 3
    assert props["BisectBatchOnFunctionError"] is True
    assert props["FunctionResponseTypes"] == ["ReportBatchItemFailures"]
    assert "StreamRouterDlq" in json.dumps(props["DestinationConfig"]["OnFailure"])
    [pattern] = props["FilterCriteria"]["Filters"]
    assert json.loads(pattern["Pattern"]) == {
        "dynamodb": {"NewImage": {"entity_type": {"S": ["HUB_STOCK", "SHELTER_NEED", "CLAIM", "REROUTE"]}}}
    }


def test_stream_router_may_start_only_the_lease_workflow(template):
    [statement] = [
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if "states:StartExecution" in statement["Action"]
    ]
    assert statement["Action"] == "states:StartExecution"
    assert "ClaimLease" in statement["Resource"]["Ref"]


def test_reconciler_retries_twice_then_goes_to_its_dlq(template):
    [config] = template.find_resources("AWS::Lambda::EventInvokeConfig").values()
    assert "ReconcilerFn" in json.dumps(config["Properties"]["FunctionName"])
    assert config["Properties"]["MaximumRetryAttempts"] == 2
    assert "ReconcilerDlq" in json.dumps(config["Properties"]["DestinationConfig"]["OnFailure"])


def test_api_and_router_can_start_the_reconciler(template):
    starters = {
        name[: name.index("Fn") + 2]
        for name, fn in template.find_resources("AWS::Lambda::Function").items()
        if "RECONCILER_FUNCTION" in fn["Properties"]["Environment"]["Variables"]
    }
    assert starters == {"ApiFn", "StreamRouterFn"}


def reconciler(template):
    """The environment of ReconcilerFn, and the AI-related statements of its policy, by action."""
    [function] = [
        fn["Properties"]
        for fn in template.find_resources("AWS::Lambda::Function").values()
        if fn["Properties"]["Handler"] == "blanketrun.reroute.handler.handler"
    ]
    statements = [
        statement
        for name, policy in template.find_resources("AWS::IAM::Policy").items()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if name.startswith("ReconcilerFn") and str(statement["Action"]).startswith(("ssm:", "kms:", "bedrock:"))
    ]
    return function["Environment"]["Variables"], statements


def arn(service, resource):
    return {"Fn::Join": ["", ["arn:", {"Ref": "AWS::Partition"}, f":{service}:ap-southeast-2:123456789012:{resource}"]]}


KILL_SWITCH = {
    "Action": "ssm:GetParameter",
    "Effect": "Allow",
    "Resource": arn("ssm", "parameter/blanketrun/ai_enabled"),
}


@pytest.mark.parametrize("context", [{}, {"llmProvider": "groq"}])
def test_with_groq_the_reconciler_may_read_the_key_and_nothing_else(tmp_path, context):
    template = synth(tmp_path, **context)
    environment, statements = reconciler(template)
    assert (environment["LLM_PROVIDER"], environment["LLM_MODEL"]) == ("groq", "openai/gpt-oss-120b")
    key = arn("ssm", "parameter/blanketrun/groq_api_key")
    assert statements == [
        {"Action": "ssm:GetParameter", "Effect": "Allow", "Resource": key},
        {
            "Action": "kms:Decrypt",
            "Effect": "Allow",
            "Resource": arn("kms", "key/*"),
            "Condition": {
                "StringEquals": {
                    "kms:ViaService": "ssm.ap-southeast-2.amazonaws.com",
                    "kms:EncryptionContext:PARAMETER_ARN": key,
                }
            },
        },
        KILL_SWITCH,
    ]
    assert functions_allowed_to(template, "groq_api_key") == {"ReconcilerFn"}


def test_with_bedrock_the_reconciler_may_call_only_nova_lite_in_sydney(tmp_path):
    template = synth(tmp_path, llmProvider="bedrock")
    environment, statements = reconciler(template)
    assert (environment["LLM_PROVIDER"], environment["BEDROCK_REGION"]) == ("bedrock", "ap-southeast-2")
    nova = "arn:aws:bedrock:ap-southeast-2::foundation-model/amazon.nova-lite-v1:0"
    assert statements == [{"Action": "bedrock:InvokeModel", "Effect": "Allow", "Resource": nova}, KILL_SWITCH]
    assert functions_allowed_to(template, "bedrock:") == {"ReconcilerFn"}


def test_without_a_provider_the_reconciler_may_use_no_model(tmp_path):
    environment, statements = reconciler(synth(tmp_path, llmProvider="none"))
    assert environment["LLM_PROVIDER"] == "none"
    assert statements == [KILL_SWITCH]


def test_the_groq_model_can_be_chosen_and_a_provider_typo_is_reported(tmp_path):
    assert reconciler(synth(tmp_path, llmModel="openai/gpt-oss-20b"))[0]["LLM_MODEL"] == "openai/gpt-oss-20b"
    with pytest.raises(ValueError, match="llmProvider"):
        synth(tmp_path, llmProvider="gorq")


@pytest.mark.parametrize(("region", "expected"), [(None, "ap-southeast-2"), ("eu-west-1", "eu-west-1")])
def test_the_region_is_sydney_unless_told_otherwise(tmp_path, region, expected):
    """Runs the real app, as `cdk synth` does. Placeholder packages, so no build is needed."""
    env = {name: value for name, value in os.environ.items() if name != "REGION"}
    env |= {"CDK_OUTDIR": str(tmp_path), "CDK_DEFAULT_REGION": "us-west-2"} | ({"REGION": region} if region else {})
    for package in ("core", "ai"):
        (INFRA.parent / "build" / package).mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "app.py"], cwd=INFRA, env=env, check=True)
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["artifacts"]["BlanketRunStack"]["environment"].endswith(f"/{expected}")


def test_a_deploy_creates_neither_the_kill_switch_nor_the_key(template):
    template.resource_count_is("AWS::SSM::Parameter", 0)
    assert functions_allowed_to(template, "ssm:GetParameter") == {"ReconcilerFn"}
    assert functions_allowed_to(template, ":parameter/blanketrun/ai_enabled") == {"ReconcilerFn"}


@pytest.mark.parametrize(
    ("context", "available"),
    [
        ({}, "true"),
        ({"aiAvailable": "true"}, "true"),
        ({"aiAvailable": "false"}, "false"),
        ({"aiAvailable": False}, "false"),
    ],
)
def test_ai_can_be_left_out_at_deploy_time(tmp_path, context, available):
    synth(tmp_path, **context).has_resource_properties(
        "AWS::Lambda::Function",
        {
            "Handler": "blanketrun.reroute.handler.handler",
            "Environment": {"Variables": Match.object_like({"AI_AVAILABLE": available})},
        },
    )


def test_a_typo_in_ai_available_is_reported(tmp_path):
    with pytest.raises(ValueError, match="aiAvailable"):
        synth(tmp_path, aiAvailable="flase")


@pytest.mark.parametrize("origin", ["main.abc.amplifyapp.com", "https://main.abc.amplifyapp.com/board"])
def test_a_web_origin_that_no_browser_sends_is_reported(tmp_path, origin):
    with pytest.raises(ValueError, match="webOrigin"):
        synth(tmp_path, webOrigin=origin)


def test_the_web_app_may_call_the_api(template, tmp_path):
    def cors(of):
        [api] = of.find_resources("AWS::ApiGatewayV2::Api").values()
        return api["Properties"]["CorsConfiguration"]

    assert cors(template)["AllowOrigins"] == ["http://localhost:5173"]
    assert cors(template)["MaxAge"] == 600
    assert set(cors(template)["AllowMethods"]) == {"GET", "POST", "PUT"}
    deployed = cors(synth(tmp_path, webOrigin="https://main.abc.amplifyapp.com/"))
    assert deployed["AllowOrigins"] == ["http://localhost:5173", "https://main.abc.amplifyapp.com"]


def test_the_router_may_read_the_table(template):
    assert "StreamRouterFn" in functions_allowed_to(template, "dynamodb:Query")


def synth(tmp_path, **context):
    (tmp_path / "placeholder.py").write_text("")
    env = cdk.Environment(account="123456789012", region="ap-southeast-2")
    app = cdk.App(context=context)
    stack = BlanketRunStack(app, "Stack", code_path=str(tmp_path), ai_code_path=str(tmp_path), env=env)
    return Template.from_stack(stack)


def functions_allowed_to(template, action):
    """Names of the functions whose own policy has this action."""
    return {
        name[: name.index("Fn") + 2]
        for name, policy in template.find_resources("AWS::IAM::Policy").items()
        if action in json.dumps(policy["Properties"]["PolicyDocument"])
    }


def test_the_reconciler_may_write_a_proposal_and_mark_its_claim(template):
    [actions] = [
        statement["Action"]
        for name, policy in template.find_resources("AWS::IAM::Policy").items()
        if name.startswith("ReconcilerFn")
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if "dynamodb" in json.dumps(statement["Action"])
    ]
    assert actions == [f"dynamodb:{name}" for name in ("Query", "GetItem", "PutItem", "UpdateItem")]


def test_alerts_come_from_the_lease_and_the_reconciler_only(template):
    template.resource_count_is("AWS::SNS::Topic", 1)
    assert functions_allowed_to(template, "sns:Publish") == {"LeaseFn", "ReconcilerFn"}


def test_the_coordinators_address_is_given_at_deploy_time(template, tmp_path):
    template.resource_count_is("AWS::SNS::Subscription", 0)
    with_address = synth(tmp_path, alertEmail="coordinator@example.org")
    with_address.has_resource_properties(
        "AWS::SNS::Subscription", {"Protocol": "email", "Endpoint": "coordinator@example.org"}
    )


def test_the_weather_is_fetched_every_half_hour(template):
    [schedule] = template.find_resources("AWS::Scheduler::Schedule").values()
    assert schedule["Properties"]["ScheduleExpression"] == "rate(30 minutes)"
    assert "WeatherFn" in json.dumps(schedule["Properties"]["Target"]["Arn"])
    [policy] = [
        policy["Properties"]["PolicyDocument"]
        for name, policy in template.find_resources("AWS::IAM::Policy").items()
        if name.startswith("WeatherFn")
    ]
    actions = [statement["Action"] for statement in policy["Statement"] if "dynamodb" in json.dumps(statement)]
    assert actions == ["dynamodb:PutItem"]


def test_pages_may_only_listen_and_only_the_router_may_publish(template):
    [api] = template.find_resources("AWS::AppSync::Api").values()
    config = api["Properties"]["EventConfig"]
    assert config["ConnectionAuthModes"] == config["DefaultSubscribeAuthModes"] == [{"AuthType": "API_KEY"}]
    assert config["DefaultPublishAuthModes"] == [{"AuthType": "AWS_IAM"}]
    [namespace] = template.find_resources("AWS::AppSync::ChannelNamespace").values()
    assert namespace["Properties"]["Name"] == "sessions"
    assert not {"PublishAuthModes", "SubscribeAuthModes"} & set(namespace["Properties"])  # the defaults apply
    assert functions_allowed_to(template, "appsync:EventPublish") == {"StreamRouterFn"}


def test_the_web_app_gets_its_events_settings_from_the_outputs(template):
    assert {"ApiUrl", "EventsUrl", "EventsKey"} <= set(template.find_outputs("*"))
