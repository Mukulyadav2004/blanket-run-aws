"""Put a reroute proposal into words, with Amazon Nova if possible and a template if not.

The model picks an option by its index and writes two short texts. Shelter ids and quantities always
come from code. Anything wrong with the answer means the template is used, so this never fails.
"""

import json
import os
import queue
import re
import threading
from collections.abc import Callable
from typing import Literal, NamedTuple

from aws_lambda_powertools import Logger, single_metric
from aws_lambda_powertools.metrics import MetricUnit
from aws_lambda_powertools.utilities import parameters
from pydantic import BaseModel, Field

from blanketrun.reroute.scorer import Option

logger = Logger()

ITEM_WORDS = {"BLANKET_WOOL": "blankets", "JACKET_ADULT": "jackets", "JACKET_CHILD": "kids' jackets"}
NUMBER = re.compile(r"\d+(?:\.\d+)?")
SYSTEM_PROMPT = (
    "You are Blanket Run's winter dispatch assistant. Choose ONE option by its index. "
    "Prefer shelters marked CRITICAL and short detours. "
    "If code_frost is true, tonight is dangerously cold, and a CRITICAL shelter is worth a longer detour. "
    "Name only the shelter you chose and, if useful, the one the volunteer is leaving. "
    "Use only numbers that appear in its option. "
    "Write the volunteer message in friendly Hinglish, under 200 characters. "
    "Write the rationale for the coordinator in one English sentence."
)


class Wording(BaseModel):
    choice: int = Field(ge=0, le=2, description="Index of the chosen option")
    rationale: str = Field(min_length=10, max_length=220)
    volunteer_message: str = Field(min_length=10, max_length=200)
    language: Literal["hinglish", "english"]


class Plan(NamedTuple):
    choice: int  # index into the options
    rationale: str
    volunteer_message: str
    source: str


class Rejected(Exception):
    """The model's answer broke a rule. The reason is a value of the AiFallback metric."""

    def __init__(self, reason: str, detail: str):
        super().__init__(detail)
        self.reason = reason


def plan_reroute(
    options: list[Option],
    *,
    sku: str,
    qty: int,
    source_name: str,
    shelter_names: set[str],
    code_frost: bool,
    session_flag: bool,
    seconds: float,
) -> Plan:
    """Choose an option and word it, spending at most `seconds` on the model. Never raises."""
    if os.environ.get("AI_AVAILABLE") == "true":
        try:
            if not (session_flag and _kill_switch_allows()):
                raise Rejected("kill_switch", "AI is switched off")
            answer = _within(seconds, lambda: _ask(options, sku, qty, source_name, code_frost))
            _check(answer, options, qty, shelter_names - {source_name})
            return Plan(answer.choice, answer.rationale, answer.volunteer_message, "BEDROCK_NOVA")
        except Exception as error:
            _count_fallback(error)
    return template_plan(options, sku)


def _count_fallback(error: Exception) -> None:
    if isinstance(error, Rejected):
        reason = error.reason
    else:
        reason = "timeout" if isinstance(error, TimeoutError) else "error"
    logger.warning("AI wording not used", extra={"reason": reason, "detail": f"{type(error).__name__}: {error}"})
    with single_metric(name="AiFallback", unit=MetricUnit.Count, value=1, namespace="BlanketRun") as metric:
        metric.add_dimension("reason", reason)


def template_plan(options: list[Option], sku: str) -> Plan:
    """The best-scored option, in fixed words."""
    best = options[0]
    item = ITEM_WORDS.get(sku, "items")
    return Plan(
        choice=0,
        rationale=f"Highest score: {best.open_qty} needed, {best.detour_km:.1f} km extra.",
        volunteer_message=f"{best.name} ko abhi {item} chahiye — sirf {best.detour_km:.1f} km extra. Wahan le jaoge?",
        source="DETERMINISTIC_FALLBACK",
    )


def _kill_switch_allows() -> bool:
    """The operator creates the parameter to switch AI off. Until then it does not exist, and AI is on."""
    try:
        return parameters.get_parameter(os.environ["AI_PARAMETER"], max_age=60) == "true"
    except Exception as error:
        # Powertools raises an error of its own while it handles the one from AWS.
        response = getattr(error.__context__, "response", {})
        if response.get("Error", {}).get("Code") == "ParameterNotFound":
            return True
        logger.exception("Could not read the AI kill switch, so AI stays off")
        return False


def _ask(options: list[Option], sku: str, qty: int, source_name: str, code_frost: bool) -> Wording:
    choices = [
        {
            "index": index,
            "name": option.name,
            "severity": option.severity,
            "open_qty": option.open_qty,
            "detour_km": round(option.detour_km, 1),
            "need_may_be_outdated": option.stale,
        }
        for index, option in enumerate(options)
    ]
    prompt = json.dumps(
        {
            "item": ITEM_WORDS.get(sku, "items"),
            "qty": qty,
            "leaving": source_name,
            "code_frost": code_frost,
            "options": choices,
        },
        ensure_ascii=False,
    )
    return _build_agent()(prompt, structured_output_model=Wording).structured_output


def _build_agent():
    # Imported here, because Strands is slow to load and not needed when AI is off.
    from botocore.config import Config
    from strands import Agent
    from strands.models import BedrockModel

    model = BedrockModel(
        model_id=os.environ["BEDROCK_MODEL_ID"],
        region_name=os.environ["BEDROCK_REGION"],
        streaming=False,
        boto_client_config=Config(connect_timeout=3, read_timeout=8, retries={"max_attempts": 1}),
    )
    return Agent(model=model, system_prompt=SYSTEM_PROMPT, callback_handler=None)


def _within(seconds: float, work: Callable[[], Wording]) -> Wording:
    """Run work in a thread of its own, so a call that hangs can never block the next one."""
    if seconds <= 0:
        raise TimeoutError("No time left for the model")
    outcome: queue.SimpleQueue = queue.SimpleQueue()

    def run() -> None:
        try:
            outcome.put((work(), None))
        except Exception as error:
            outcome.put((None, error))

    threading.Thread(target=run, name="ai-wording", daemon=True).start()
    try:
        answer, error = outcome.get(timeout=seconds)
    except queue.Empty:
        raise TimeoutError(f"No answer within {seconds:.1f} s") from None
    if error is not None:
        raise error
    return answer


def _check(answer: Wording, options: list[Option], qty: int, other_names: set[str]) -> None:
    if not isinstance(answer, Wording):
        raise Rejected("error", "no structured answer")
    if answer.choice >= len(options):
        raise Rejected("bad_choice", f"choice {answer.choice} of {len(options)} options")
    chosen = options[answer.choice]
    text = f"{answer.rationale} {answer.volunteer_message}"
    for name in other_names - {chosen.name}:
        # People shorten names, so the first word ("Hadapsar") already counts as naming the shelter.
        if re.search(rf"\b{re.escape(name.split()[0])}\b", text, re.IGNORECASE):
            raise Rejected("foreign_name", f"names another shelter: {name}")
    allowed = {float(qty), float(chosen.open_qty), round(chosen.detour_km, 1)}
    wrong = [number for number in NUMBER.findall(text) if float(number) not in allowed]
    if wrong:
        raise Rejected("bad_number", f"numbers that are not in the option: {', '.join(wrong)}")
