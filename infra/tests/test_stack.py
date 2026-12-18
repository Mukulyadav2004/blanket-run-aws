import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match, Template

from blanketrun_stack import BlanketRunStack


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    # A stand-in asset, so the tests do not need `make build-lambda` first.
    code = tmp_path_factory.mktemp("core")
    (code / "placeholder.py").write_text("")
    stack = BlanketRunStack(cdk.App(), "BlanketRunStack", code_path=str(code))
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
