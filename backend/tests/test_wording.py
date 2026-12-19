import json
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import boto3
import pytest
from botocore.exceptions import ClientError
from pydantic import ValidationError

from blanketrun.ledger.needs import set_need
from blanketrun.reroute import reconciler, wording
from blanketrun.reroute.scorer import Option
from blanketrun.reroute.wording import Wording, plan_reroute

SWARGATE = Option("b", "Swargate Bus Stand Shelter", 25, 1.12, "CRITICAL", False, 14.2)
HADAPSAR = Option("c", "Hadapsar Community Hall", 20, 7.0, "NORMAL", False, 1.9)
NAMES = {SWARGATE.name, HADAPSAR.name, "Shivajinagar Night Shelter", "Yerawada Shelter"}
FALLBACK = "DETERMINISTIC_FALLBACK"


def answer(choice=0, message="Swargate ko 15 blankets chahiye, sirf 1.1 km extra!", rationale="Critical and close by."):
    return Wording(choice=choice, rationale=rationale, volunteer_message=message, language="hinglish")


@pytest.fixture
def model(monkeypatch):
    """A fake agent. Set model.reply to a Wording, an exception or a function; model.prompts are the calls."""
    fake = SimpleNamespace(reply=answer(), prompts=[], kill_switch="true")

    def agent(prompt, structured_output_model):
        assert structured_output_model is Wording
        fake.prompts.append(prompt)
        reply = fake.reply() if callable(fake.reply) else fake.reply
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(structured_output=reply)

    monkeypatch.setenv("AI_AVAILABLE", "true")
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setenv("AI_PARAMETER", "/blanketrun/ai_enabled")
    monkeypatch.setattr(wording, "_build_agent", lambda: agent)
    monkeypatch.setattr(wording.parameters, "get_parameter", lambda *_, **__: fake.kill_switch)
    return fake


def plan(session_flag=True, seconds=10, options=(SWARGATE, HADAPSAR), code_frost=False):
    return plan_reroute(
        list(options),
        sku="BLANKET_WOOL",
        qty=15,
        source_name="Shivajinagar Night Shelter",
        shelter_names=NAMES,
        code_frost=code_frost,
        session_flag=session_flag,
        seconds=seconds,
    )


def test_a_valid_answer_is_used(model):
    result = plan()
    assert (result.choice, result.source) == (0, "BEDROCK_NOVA")
    assert result.volunteer_message == model.reply.volunteer_message
    assert '"shelter_id"' not in model.prompts[0]


def test_the_model_is_told_about_code_frost(model):
    for code_frost in (True, False):
        plan(code_frost=code_frost)
        assert json.loads(model.prompts[-1])["code_frost"] is code_frost
    assert "code_frost" in wording.SYSTEM_PROMPT


def test_the_model_may_prefer_another_option(model):
    model.reply = answer(choice=1, message="Hadapsar ko blankets chahiye, wahan le jaoge?")
    assert (plan().choice, plan().source) == (1, "BEDROCK_NOVA")


@pytest.fixture
def reasons(monkeypatch):
    """The reason dimension of every AiFallback metric."""
    counted = []

    class Metric:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def add_dimension(self, name, value):
            if name == "reason":
                counted.append(value)
            else:
                assert (name, value) == ("provider", "bedrock")

    monkeypatch.setattr(wording, "single_metric", lambda name, **_: Metric())
    return counted


def test_the_shelter_being_left_may_be_named(model, reasons):
    model.reply = answer(message="Shivajinagar full hai, Swargate ko 15 blankets chahiye!")
    assert plan().source == "BEDROCK_NOVA"
    assert reasons == []


@pytest.mark.parametrize(
    "rationale", ["Option 0 is CRITICAL and only 1.1 km away.", "Closer than Yerawada, and critical."]
)
def test_only_the_message_people_see_is_checked(model, reasons, rationale):
    model.reply = answer(rationale=rationale)
    result = plan()
    assert (result.source, result.rationale) == ("BEDROCK_NOVA", rationale)
    assert reasons == []
    assert "Do not mention option numbers." in wording.SYSTEM_PROMPT


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (answer(choice=2), "bad_choice"),
        (answer(message="Yerawada Shelter ko blankets chahiye!"), "foreign_name"),
        (answer(message="Swargate chalo, ya phir hadapsar chale jao."), "foreign_name"),
        (answer(message="Swargate ko 40 blankets chahiye, jaldi!"), "bad_number"),
        (answer(message="Option 0 sahi hai, Swargate chalo!"), "bad_number"),
        (None, "error"),
        (RuntimeError("AccessDeniedException"), "error"),
    ],
)
def test_a_bad_answer_falls_back_to_the_template(model, reasons, reply, reason):
    model.reply = reply
    result = plan()
    assert len(model.prompts) == 1
    assert (result.choice, result.source) == (0, FALLBACK)
    assert SWARGATE.name in result.volunteer_message
    assert reasons == [reason]


def test_a_choice_the_schema_forbids_never_becomes_an_answer():
    with pytest.raises(ValidationError):
        answer(choice=3)


def test_a_slow_model_is_given_up_on(model, reasons):
    release = threading.Event()
    model.reply = lambda: release.wait(10) and answer()
    assert plan(seconds=0.05).source == FALLBACK
    model.reply = answer()
    assert plan().source == "BEDROCK_NOVA"  # the hanging call does not block the next one
    release.set()
    assert reasons == ["timeout"]


def test_the_model_is_never_called_when_ai_is_off(model, reasons, monkeypatch):
    assert plan(session_flag=False).source == FALLBACK
    assert plan(seconds=0).source == FALLBACK
    model.kill_switch = "false"
    assert plan().source == FALLBACK

    def unreadable(*_, **__):
        raise RuntimeError("no access")

    monkeypatch.setattr(wording.parameters, "get_parameter", unreadable)
    assert plan().source == FALLBACK
    assert reasons == ["kill_switch", "timeout", "kill_switch", "kill_switch"]
    monkeypatch.setenv("AI_AVAILABLE", "false")  # not deployed at all, so nothing to count
    assert plan().source == FALLBACK
    assert len(reasons) == 4
    assert model.prompts == []


def test_the_kill_switch_is_on_until_the_operator_creates_it_and_off_when_unreadable(tables, monkeypatch):
    name, ssm = "/blanketrun/ai_enabled", boto3.client("ssm")
    monkeypatch.setenv("AI_PARAMETER", name)

    def allowed():
        wording.parameters.clear_caches()
        return wording._kill_switch_allows()

    assert allowed() is True  # right after the first deploy
    for value in ("false", "true"):
        ssm.put_parameter(Name=name, Value=value, Type="String", Overwrite=True)
        assert allowed() is (value == "true")
    ssm.delete_parameter(Name=name)
    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetParameter")
    monkeypatch.setattr(wording.parameters.SSMProvider, "_get", Mock(side_effect=denied))
    assert allowed() is False


def test_the_real_agent_can_be_built(monkeypatch):
    """Catches a Strands upgrade that changes its arguments. It makes no call."""
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    agent = wording._build_agent()
    assert agent.model.get_config()["model_id"] == "amazon.nova-lite-v1:0"


def test_the_proposal_takes_ids_and_quantities_from_code(session, model):
    model.reply = answer(message="Swargate ko 15 blankets chahiye, wahan le jaoge?")
    set_need("abcd1234", "a", "BLANKET_WOOL", 0)
    [reroute_id] = reconciler.reconcile("abcd1234", "a", "BLANKET_WOOL")
    proposal = session()[f"REROUTE#{reroute_id}"]
    assert (proposal["to_shelter"], proposal["qty"]) == ("b", 15)
    assert proposal["decision_source"] == "BEDROCK_NOVA"
    assert proposal["volunteer_message"] == model.reply.volunteer_message


def test_other_functions_do_not_need_the_ai_packages():
    """Only ReconcilerFn is packaged with them."""
    script = (
        "import sys; sys.modules.update(pydantic=None, strands=None)\n"
        "import blanketrun.api.handler, blanketrun.storm.handler, blanketrun.lease.handler, blanketrun.stream.handler"
    )
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
