import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import boto3
import pytest
from strands.models import BedrockModel
from strands.models.openai import OpenAIModel

from blanketrun.common.topology import AI_PARAMETER, GROQ_KEY_PARAMETER
from blanketrun.reroute import llm, wording
from blanketrun.reroute.scorer import Option

KEY = "gsk_a-made-up-key"
SWARGATE = Option("b", "Swargate Bus Stand Shelter", 25, 1.12, "CRITICAL", False, 14.2)
ANSWER = {
    "choice": 0,
    "rationale": "Critical and close by.",
    "volunteer_message": "Swargate ko 15 blankets chahiye, wahan le jaoge?",
    "language": "hinglish",
}


@pytest.fixture(autouse=True)
def aws(tables, monkeypatch):
    """An AWS account without parameters, and a fresh Lambda instance."""
    for name in ("LLM_PROVIDER", "LLM_MODEL", "BEDROCK_REGION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AI_AVAILABLE", "true")
    monkeypatch.setenv("AI_PARAMETER", AI_PARAMETER)
    forget()
    yield
    forget()


def forget():
    llm._groq_key.cache_clear()
    llm.parameters.clear_caches()


def store_key(value=KEY):
    boto3.client("ssm").put_parameter(Name=GROQ_KEY_PARAMETER, Value=value, Type="SecureString", Overwrite=True)


def plan(seconds=10):
    return wording.plan_reroute(
        [SWARGATE],
        sku="BLANKET_WOOL",
        qty=15,
        source_name="Shivajinagar Night Shelter",
        shelter_names={SWARGATE.name, "Shivajinagar Night Shelter"},
        code_frost=False,
        session_flag=True,
        seconds=seconds,
    )


@pytest.fixture
def groq(monkeypatch):
    """A stand-in for Groq on this computer, behind the real Strands and OpenAI clients."""
    fake = SimpleNamespace(status=200, calls=[], talks_first=False, answers=threading.Event())
    fake.answers.set()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["content-length"])))
            fake.calls.append((self.path, self.headers["authorization"], request))
            call = {"name": request["tools"][0]["function"]["name"], "arguments": json.dumps(ANSWER)}
            fake.answers.wait(5)
            message = {
                "role": "assistant",
                "content": None,
                "reasoning": "Hadapsar is 99 km away, so Swargate.",
                "tool_calls": [{"id": "1", "type": "function", "function": call}],
            }
            if fake.talks_first and "tool_choice" not in request:
                message = {"role": "assistant", "content": "Swargate it is.", "reasoning": "Easy."}
            reason = "tool_calls" if "tool_calls" in message else "stop"
            reply = {
                "id": "1",
                "object": "chat.completion",
                "created": 1,
                "model": request["model"],
                "choices": [{"index": 0, "message": message, "finish_reason": reason}],
            }
            body = json.dumps(reply if fake.status == 200 else {"error": {"message": "Invalid API Key"}}).encode()
            self.send_response(fake.status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(llm, "GROQ_URL", f"http://127.0.0.1:{server.server_port}/openai/v1")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    yield fake
    server.shutdown()
    server.server_close()


def test_bedrock_is_nova_lite_in_sydney(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    model = llm.make_model()
    assert isinstance(model, BedrockModel)
    assert model.get_config()["model_id"] == "amazon.nova-lite-v1:0"
    assert model.client.meta.region_name == "ap-southeast-2"
    monkeypatch.setenv("BEDROCK_REGION", "eu-west-1")
    assert llm.make_model().client.meta.region_name == "eu-west-1"


def test_groq_is_gpt_oss_unless_another_model_is_named(monkeypatch):
    store_key()
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    model = llm.make_model()
    assert isinstance(model, OpenAIModel)
    assert model.get_config()["model_id"] == "openai/gpt-oss-120b"
    assert model.client_args["base_url"] == "https://api.groq.com/openai/v1"
    assert model.get_config()["params"] == {"reasoning_effort": "low"}
    monkeypatch.setenv("LLM_MODEL", "llama-3.3-70b-versatile")
    other = llm.make_model().get_config()
    assert (other["model_id"], other["params"]) == ("llama-3.3-70b-versatile", {})  # it would refuse the setting


def test_groq_words_a_proposal_with_the_decrypted_key(groq):
    store_key(f"{KEY}\n")  # as pasted
    result = plan()
    assert (result.source, result.volunteer_message) == ("GROQ", ANSWER["volunteer_message"])
    [(path, authorization, request)] = groq.calls
    assert (path, authorization) == ("/openai/v1/chat/completions", f"Bearer {KEY}")
    assert (request["model"], request["reasoning_effort"]) == ("openai/gpt-oss-120b", "low")


def test_a_model_that_talks_first_is_made_to_fill_in_the_form(groq):
    store_key()
    groq.talks_first = True
    assert plan().source == "GROQ"
    first, second = (request for _, _, request in groq.calls)
    assert "tool_choice" not in first
    assert second["tool_choice"]["function"]["name"] == "Wording"


def test_a_model_that_thinks_too_long_is_given_up_on(groq, capsys):
    store_key()
    llm.make_model()  # loads the packages, so that only the model's time counts
    groq.answers.clear()
    started = time.monotonic()
    assert plan(seconds=1).source == "DETERMINISTIC_FALLBACK"
    assert time.monotonic() - started < 2
    groq.answers.set()
    assert '"reason":"timeout"' in capsys.readouterr().out


def test_the_key_is_read_once(groq):
    store_key()
    plan()
    boto3.client("ssm").delete_parameter(Name=GROQ_KEY_PARAMETER)
    llm.parameters.clear_caches()
    assert plan().source == "GROQ"


def test_without_a_key_the_template_is_used_until_there_is_one(groq, capsys):
    assert plan().source == "DETERMINISTIC_FALLBACK"
    assert groq.calls == []
    metrics = [json.loads(line) for line in capsys.readouterr().out.splitlines() if '"_aws"' in line]
    assert [(metric["provider"], metric["reason"]) for metric in metrics] == [("groq", "error")]
    store_key()
    assert plan().source == "GROQ"


def test_a_refused_key_falls_back_and_is_never_logged(groq, caplog):
    store_key()
    groq.status = 401
    assert plan().source == "DETERMINISTIC_FALLBACK"
    written = "".join(str(vars(record)) for record in caplog.records)
    assert "Invalid API Key" in written
    assert KEY not in written


@pytest.mark.parametrize("provider", [None, "none"])
def test_with_no_provider_ai_is_off(provider, monkeypatch, capsys):
    if provider:
        monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setattr(wording, "_build_agent", lambda: pytest.fail("AI is off"))
    assert plan().source == "DETERMINISTIC_FALLBACK"
    assert "AiFallback" not in capsys.readouterr().out
    with pytest.raises(ValueError, match="no model"):
        llm.make_model()


def test_an_unknown_provider_falls_back(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gorq")
    assert plan().source == "DETERMINISTIC_FALLBACK"
