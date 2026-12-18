import json
import re
from pathlib import Path

import pytest
from test_stack import synth

BACKEND = Path(__file__).resolve().parents[2] / "backend" / "blanketrun"


@pytest.fixture(scope="module")
def template(tmp_path_factory):
    return synth(tmp_path_factory.mktemp("code"))


@pytest.fixture(scope="module")
def alarms(template):
    found = {}
    for logical_id, alarm in template.find_resources("AWS::CloudWatch::Alarm").items():
        name = re.sub(r"^Monitoring|[0-9A-F]{8}$", "", logical_id)
        found[name] = alarm["Properties"]
    return found


def metric_of(alarm):
    """The one metric behind an alarm, with its period and statistic."""
    [query] = alarm["Metrics"]
    stat = query["MetricStat"]
    return {**stat["Metric"], "Period": stat["Period"], "Stat": stat["Stat"]}


def test_the_alarms_and_that_each_one_emails_the_coordinator(template, alarms):
    assert set(alarms) == {
        "ReconcilerDeadLetters",
        "StreamRouterDeadLetters",
        "WeatherScheduleDeadLetters",
        "LeaseWorkflowFailed",
        "WeatherMissing",
    }
    [topic] = template.find_resources("AWS::SNS::Topic")
    assert all(alarm["AlarmActions"] == [{"Ref": topic}] for alarm in alarms.values())


def test_every_dead_letter_queue_has_an_alarm_on_its_first_message(template, alarms):
    watched = [a for name, a in alarms.items() if name.endswith("DeadLetters")]
    names = {metric_of(a)["Dimensions"][0]["Value"]["Fn::GetAtt"][0] for a in watched}
    assert names == set(template.find_resources("AWS::SQS::Queue"))
    for alarm in watched:
        assert metric_of(alarm)["MetricName"] == "ApproximateNumberOfMessagesVisible"
        assert (alarm["Threshold"], alarm["ComparisonOperator"]) == (1, "GreaterThanOrEqualToThreshold")
        assert alarm["TreatMissingData"] == "notBreaching"


def test_the_weather_alarm_also_goes_off_when_there_is_no_data_at_all(alarms):
    alarm = alarms["WeatherMissing"]
    metric = metric_of(alarm)
    assert (metric["Namespace"], metric["MetricName"]) == ("BlanketRun", "WeatherUpdated")
    assert metric["Dimensions"] == [{"Name": "service", "Value": "blanketrun"}]
    assert (metric["Period"], metric["Stat"]) == (3600, "Sum")
    assert (alarm["Threshold"], alarm["ComparisonOperator"]) == (1, "LessThanThreshold")
    assert alarm["TreatMissingData"] == "breaching"


def test_alarms_may_publish_to_the_topic(template):
    """enforce_ssl replaces the topic's default policy, so CloudWatch needs a statement of its own."""
    [policy] = template.find_resources("AWS::SNS::TopicPolicy").values()
    allowed = [s for s in policy["Properties"]["PolicyDocument"]["Statement"] if s["Effect"] == "Allow"]
    assert any(
        s["Principal"] == {"Service": "cloudwatch.amazonaws.com"} and s["Action"] == "sns:Publish" for s in allowed
    )


def test_the_dashboard_shows_only_metrics_that_the_code_writes(template):
    [dashboard] = template.find_resources("AWS::CloudWatch::Dashboard").values()
    assert dashboard["Properties"]["DashboardName"] == "BlanketRun"
    body = json.dumps(dashboard["Properties"]["DashboardBody"]).replace("\\", "")
    shown = set(re.findall(r'"BlanketRun","(\w+)"', body))
    assert {"ClaimCommitted", "ClaimOutOfStock", "LeaseExpired", "RerouteProposed", "WeatherUpdated"} <= shown
    source = "".join(path.read_text() for path in BACKEND.rglob("*.py"))
    assert [name for name in sorted(shown) if f'"{name}"' not in source] == []
