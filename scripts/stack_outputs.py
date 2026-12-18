"""Use what `make deploy` wrote down about the deployed stack. Never calls AWS.

  show     print the addresses and the key that other steps need
  web-env  write web/.env.production, so that a production build of the web app finds the API
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STACK = "BlanketRunStack"
# Stack output -> the setting of the web app it fills in.
SETTINGS = {"ApiUrl": "VITE_API_URL", "EventsUrl": "VITE_EVENTS_URL", "EventsKey": "VITE_EVENTS_KEY"}


def read_outputs(path: Path) -> dict[str, str]:
    """Return the three outputs, or stop with a sentence that says what to do."""
    try:
        outputs = json.loads(path.read_text())[STACK]
        return {name: outputs[name] for name in SETTINGS}
    except FileNotFoundError:
        sys.exit(f"{path} does not exist yet. Run `make deploy` first.")
    except (KeyError, ValueError):
        sys.exit(f"{path} is incomplete. Run `make deploy` again.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["show", "web-env"])
    parser.add_argument("--outputs", type=Path, default=ROOT / "build" / "outputs.json")
    parser.add_argument("--env-file", type=Path, default=ROOT / "web" / ".env.production")
    args = parser.parse_args()
    outputs = read_outputs(args.outputs)

    if args.action == "show":
        print("\nDeployed. The web app needs these three (`make web-zip` fills them in for you):\n")
        for name, value in outputs.items():
            print(f"  {name:<10} {value}")
        print()
    else:
        args.env_file.write_text("".join(f"{SETTINGS[name]}={value}\n" for name, value in outputs.items()))
        print(f"Wrote {args.env_file}")


if __name__ == "__main__":
    main()
