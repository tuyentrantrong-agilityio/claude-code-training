#!/usr/bin/env bash
# Runs backend and frontend checks, prints failures, then a summary table.
# Usage: run_checks.sh [backend|frontend]   (run from anywhere inside the repo)
set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
WHICH="${1:-all}"
LOG="$(mktemp -d)"
NAMES=()
CODES=()

run() { # name dir command...
  local name="$1" dir="$2"; shift 2
  (cd "$ROOT/$dir" && "$@") >"$LOG/${#NAMES[@]}.log" 2>&1
  NAMES+=("$name"); CODES+=($?)
}

if [ "$WHICH" = all ] || [ "$WHICH" = backend ]; then
  run "backend: sync" backend uv sync
  run "backend: ruff check" backend uv run ruff check .
  run "backend: ruff format" backend uv run ruff format --check .
  run "backend: mypy" backend uv run mypy
  run "backend: pytest" backend uv run pytest
fi
if [ "$WHICH" = all ] || [ "$WHICH" = frontend ]; then
  run "frontend: install" frontend npm install
  run "frontend: format:check" frontend npm run format:check
  run "frontend: lint" frontend npm run lint
  run "frontend: typecheck" frontend npm run typecheck
  run "frontend: test" frontend npm run test
  run "frontend: build" frontend npm run build
fi

fail=0
for i in "${!NAMES[@]}"; do
  if [ "${CODES[$i]}" -ne 0 ]; then
    fail=1
    echo "=== FAILED: ${NAMES[$i]} (last 40 lines) ==="
    tail -n 40 "$LOG/$i.log"
  fi
done
echo
echo "Summary"
printf '%-28s %-6s %s\n' CHECK RESULT EXIT
for i in "${!NAMES[@]}"; do
  r=pass; [ "${CODES[$i]}" -ne 0 ] && r=FAIL
  printf '%-28s %-6s %s\n' "${NAMES[$i]}" "$r" "${CODES[$i]}"
done
echo "(pytest skips integration tests when PostgreSQL is not running)"
exit $fail
