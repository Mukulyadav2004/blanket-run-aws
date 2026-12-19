import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

from blanketrun.reroute import wording
from blanketrun.reroute.wording import Wording

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "llm_smoke.py"


@pytest.fixture
def smoke(monkeypatch):
    """The script, with a fake agent that gives this reply."""
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")  # restores what the script sets
    spec = importlib.util.spec_from_file_location("llm_smoke", SCRIPT)
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    def run(reply):
        def agent(prompt, structured_output_model):
            if isinstance(reply, Exception):
                raise reply
            return SimpleNamespace(structured_output=reply)

        monkeypatch.setattr(wording, "_build_agent", lambda: agent)
        return script.main()

    return run


def test_it_prints_the_provider_the_choice_the_message_and_the_time(smoke, capsys):
    message = "Swargate ko 15 blankets chahiye, wahan le jaoge?"
    reply = Wording(choice=0, rationale="Critical and close by.", volunteer_message=message, language="hinglish")
    assert smoke(reply) == 0
    shown = capsys.readouterr().out
    assert all(part in shown for part in ("groq", "0 (Swargate Bus Stand Shelter)", message, "latency"))


def test_a_failure_is_one_line_and_not_a_success(smoke, capsys):
    assert smoke(RuntimeError("Operation not allowed")) == 1
    shown = capsys.readouterr().out
    assert "FAILED    RuntimeError: Operation not allowed" in shown and "latency" in shown


def test_an_answer_the_app_would_refuse_is_not_a_success(smoke, capsys):
    message = "Hadapsar ko 99 blankets chahiye, jaldi karo!"
    assert smoke(Wording(choice=1, rationale="It is close by.", volunteer_message=message, language="hinglish")) == 1
    assert "bad_number" in capsys.readouterr().out
