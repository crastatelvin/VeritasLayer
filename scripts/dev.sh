#!/usr/bin/env bash
# Run the API and the web dev server together. Ctrl-C stops both.
set -euo pipefail

cd "$(dirname "$0")/.."

cleanup() {
  local pids
  pids="$(jobs -p || true)"
  if [[ -n "$pids" ]]; then
    # shellcheck disable=SC2086
    kill $pids 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

uv run uvicorn veritas_api.main:app --reload --host 127.0.0.1 --port 8000 &
(
  cd apps/web
  npm run dev
) &

wait
