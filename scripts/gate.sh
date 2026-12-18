#!/usr/bin/env bash
# Must pass before every commit. Offline: it never calls AWS.
set -euo pipefail
cd "$(dirname "$0")/.."

git diff --check HEAD
.venv/bin/ruff check .

# Synth needs the packaged Lambdas; their contents do not matter here.
[ -d build/core ] && [ -d build/ai ] || make -j2 build-lambda
export PATH="$PWD/.venv/bin:$PATH"

# Independent checks run side by side. Each one is waited for, so no failure is lost.
pids=()
make -j2 verify & pids+=($!)
(cd infra && npx --yes aws-cdk@2 synth --quiet > /dev/null) & pids+=($!)
if [ -f web/package.json ]; then
  [ -d web/node_modules ] || npm ci --prefix web
  (cd web && npx tsc --noEmit) & pids+=($!)
  (cd web && npx vitest run) & pids+=($!)
fi
failed=0
for pid in "${pids[@]}"; do wait "$pid" || failed=1; done
[ "$failed" -eq 0 ] || { echo "GATE RED"; exit 1; }
echo "GATE GREEN"
