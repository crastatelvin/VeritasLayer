#!/usr/bin/env bash
# Regenerate docs/screenshots from the seeded demo-acme workspace.
# Manual release/GTM tool: not part of the default Playwright suite.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
export PATH="$HOME/.local/bin:$PATH"

make seed

# Checkpoint/export/retention worker so seeded decisions can reach signed
# checkpoints while the Playwright webServer manages API + Vite.
uv run vl-worker > /tmp/opencode/vl-screenshot-worker.log 2>&1 &
WORKER_PID=$!
cleanup() {
  kill "$WORKER_PID" 2>/dev/null || true
}
trap cleanup EXIT

cd apps/web
VERITAS_SCREENSHOTS=1 npx playwright test screenshots --project=chromium
