#!/usr/bin/env bash
# Must pass before every commit. Offline: it never calls AWS.
set -euo pipefail
cd "$(dirname "$0")/.."
git diff --check HEAD
.venv/bin/ruff check .
make -j2 verify
echo "GATE GREEN"
