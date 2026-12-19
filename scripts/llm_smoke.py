"""Ask the configured language model to word one fixed reroute question, the way ReconcilerFn does.

Reads LLM_PROVIDER (groq, bedrock or none), LLM_MODEL and REGION. It calls the real provider with your own
AWS sign-in, and writes nothing. Like the app, it waits 10 seconds at most. Run it with `make llm-smoke`.
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from blanketrun.common.topology import DEFAULT_REGION

os.environ["AWS_DEFAULT_REGION"] = os.environ.get("REGION") or DEFAULT_REGION
os.environ.setdefault("POWERTOOLS_SERVICE_NAME", "llm-smoke")

from blanketrun.reroute import llm, wording
from blanketrun.reroute.reconciler import AI_SECONDS
from blanketrun.reroute.scorer import Option

OPTIONS = [
    Option("b", "Swargate Bus Stand Shelter", 25, 1.12, "CRITICAL", False, 14.2),
    Option("c", "Hadapsar Community Hall", 20, 7.0, "NORMAL", False, 1.9),
    Option("d", "Yerawada Shelter", 30, 4.3, "NORMAL", True, 1.4),
]
QTY = 15
LEAVING = "Shivajinagar Night Shelter"


def main() -> int:
    print(f"provider  {llm.provider()}")
    started = time.perf_counter()
    try:
        try:
            answer = wording._within(
                AI_SECONDS, lambda: wording._ask(OPTIONS, "BLANKET_WOOL", QTY, LEAVING, code_frost=False)
            )
        finally:
            print(f"latency   {time.perf_counter() - started:.1f} s, of at most {AI_SECONDS}")
        wording._check(answer, OPTIONS, QTY, {option.name for option in OPTIONS})
    except wording.Rejected as error:
        print(f"REJECTED  {error.reason}: {error}. The app would use the standard message.")
        print(f"answer    {answer}")
        return 1
    except Exception as error:
        print(f"FAILED    {type(error).__name__}: {error}")
        return 1
    print(f"choice    {answer.choice} ({OPTIONS[answer.choice].name})")
    print(f"message   {answer.volunteer_message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
