"""The make targets around a deploy, as far as they can be checked without AWS."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUTS = {
    "ApiUrl": "https://abc.execute-api.ap-southeast-2.amazonaws.com",
    "EventsUrl": "https://xyz.appsync-api.ap-southeast-2.amazonaws.com/event",
    "EventsKey": "da2-example",
    "TableName": "BlanketRunTable",
}


def tool(action, tmp_path):
    command = [sys.executable, "scripts/stack_outputs.py", action, "--outputs", tmp_path / "outputs.json"]
    return subprocess.run([*command, "--env-file", tmp_path / "env"], cwd=ROOT, capture_output=True, text=True)


def dry_run(target, **settings):
    """What make would run. -n prints the commands and runs none of them."""
    settings_of_a_deploy = ("WEB_ORIGIN", "LLM_PROVIDER", "LLM_MODEL", "AI_AVAILABLE", "ALERT_EMAIL")
    names = (*settings_of_a_deploy, "MAKEFLAGS", "MFLAGS", "MAKELEVEL")
    env = {name: value for name, value in os.environ.items() if name not in names}
    command = ["make", "-n", target, *(f"{name}={value}" for name, value in settings.items())]
    return subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout


def test_the_outputs_are_shown_and_become_the_web_apps_settings(tmp_path):
    (tmp_path / "outputs.json").write_text(json.dumps({"BlanketRunStack": OUTPUTS}))
    shown = tool("show", tmp_path).stdout
    assert all(f"{name}" in shown and OUTPUTS[name] in shown for name in ("ApiUrl", "EventsUrl", "EventsKey"))
    assert tool("web-env", tmp_path).returncode == 0
    assert (tmp_path / "env").read_text().splitlines() == [
        f"VITE_API_URL={OUTPUTS['ApiUrl']}",
        f"VITE_EVENTS_URL={OUTPUTS['EventsUrl']}",
        f"VITE_EVENTS_KEY={OUTPUTS['EventsKey']}",
    ]


def test_without_a_deploy_it_says_what_to_do(tmp_path):
    for content in (None, "{}", "not json"):
        if content:
            (tmp_path / "outputs.json").write_text(content)
        result = tool("web-env", tmp_path)
        assert result.returncode == 1
        assert "make deploy" in result.stderr and "Traceback" not in result.stderr
        assert not (tmp_path / "env").exists()


def test_deploy_passes_its_settings_on_to_cdk():
    plain = dry_run("deploy")
    assert "deploy --require-approval never" in plain and " -c " not in plain
    full = dry_run(
        "deploy",
        WEB_ORIGIN="https://staging.abc.amplifyapp.com",
        LLM_PROVIDER="groq",
        LLM_MODEL="openai/gpt-oss-120b",
        AI_AVAILABLE="false",
        ALERT_EMAIL="coordinator@example.org",
    )
    for setting in (
        "-c webOrigin='https://staging.abc.amplifyapp.com'",
        "-c llmProvider='groq'",
        "-c llmModel='openai/gpt-oss-120b'",
        "-c aiAvailable='false'",
        "-c alertEmail='coordinator@example.org'",
    ):
        assert setting in full
