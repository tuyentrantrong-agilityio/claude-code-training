#!/usr/bin/env bash
# Starts the backend for the E2E suite: fresh database, demo data, worker, API.
# Needs PostgreSQL with pgvector, ffmpeg and uv. The database is E2E_DATABASE_URL
# (default recapz_e2e on localhost); it is wiped on every start.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../../backend"

export DATABASE_URL="${E2E_DATABASE_URL:-postgresql+asyncpg://recapz:recapz@localhost:5432/recapz_e2e}"
export APP_ENV=development
export DEV_LOGIN_ENABLED=true
export PROVIDER_STT_BATCH=fake PROVIDER_STT_STREAM=fake PROVIDER_LLM=fake
export PROVIDER_EMBEDDING=fake PROVIDER_TTS=fake
export DEEPGRAM_API_KEY= ANTHROPIC_API_KEY= OPENAI_API_KEY=
export CORS_ORIGINS='["http://localhost:5173"]'
export WORKER_POLL_INTERVAL_SECONDS=0.5
export STORAGE_DIR="${E2E_STORAGE_DIR:-$(mktemp -d)/recordings}"
export RATE_LIMIT_SIGN_IN_PER_MINUTE=0 RATE_LIMIT_TOKEN_CREATE_PER_HOUR=0

uv run python ../frontend/e2e/support/reset_db.py
uv run python -m app.db.cli migrate
uv run python -m app.db.cli seed-demo --org "Demo Team" --owner-email demo@recapz.local --owner-name "Demo Owner"

uv run python -m app.jobs.worker &
WORKER=$!
trap 'kill "$WORKER" 2>/dev/null || true' EXIT
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
