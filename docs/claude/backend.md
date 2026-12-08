# Backend

- Stack: FastAPI, SQLAlchemy async, Alembic, PostgreSQL (one schema per organization).
- Database: `docker compose up -d db` from the repository root.
- From `backend/`: `uv sync`, `uv run python -m app.db.cli migrate` (public schema, then
  every organization schema), `uv run fastapi dev app/main.py`, and in a second terminal the
  worker `uv run python -m app.jobs.worker` (needed for uploads, Retry and documents).
- Checks: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
  `uv run pytest`.
- Routers stay thin; logic lives in `app/services`.
- Every organization query runs inside the tenant scope; never build a schema name from
  user input.
- Times inside a recording are in milliseconds (`*_ms`).
- Errors follow the format of `docs/recapz/05-api-contract.md`.

## Logging and debugging

- Logs are JSON lines on stderr (`LOG_FORMAT=text` for readable local output, `LOG_LEVEL`).
  Code is in `app/core/log.py`; the API and the worker both call `configure_logging`.
- Every log line carries `request_id`, `meeting_id`, `job_id` and `org` when known. The
  API returns `X-Request-ID` (a valid incoming one is reused). The access log has one line
  per request with the route template, status and duration, never the raw path or query.
- Trace a failed meeting: find the upload request (`request_id`), then grep its
  `meeting_id`: "job queued" lines, then worker lines "job started / succeeded / attempt
  failed / failed for good" with `kind`, `attempt` and `duration_ms`.
- Unhandled errors are logged once with the request id and return a 500 in the standard
  error format with `details.request_id`.
- Owner-only job view: `GET /api/v1/admin/jobs?state=&meeting_id=&limit=` (state, attempts,
  exception type, no message text).
- Never log secrets, tokens, cookies, transcript or document text. Exception messages are
  not written to logs (only type and traceback frames); use `log_fields(...)` for extras.
