# Troubleshooting run-checks

## ruff format --check fails on every file, or scripts fail with `\r`

Cause: CRLF line endings (Windows checkout, or an editor saving CRLF). Fix:
`git config core.autocrlf input`, then convert the files (`uv run ruff format .`
rewrites Python; for shell scripts use `dos2unix`). Shell scripts must be LF.

## Tests skipped: "database is unreachable"

PostgreSQL is not running or not on the host and port of `DATABASE_URL`. Start it with
`docker compose up -d db` from the repository root, wait a few seconds, run again.
Check with `docker compose ps`. If port 5432 is taken by another Postgres, change the
port in `.env` and `docker-compose.yml` together.

## RECAPZ_TEST_DB

Integration tests create and use a separate database, `recapz_test` by default, on the
same server as `DATABASE_URL`. Set `RECAPZ_TEST_DB=<name>` to use another name (for
example when two clones share one server). Never point it at the development database:
the tests drop and recreate their schemas.

## Tests skipped: "ffmpeg and ffprobe are not installed"

Audio tests need `ffmpeg` and `ffprobe` on PATH (or `FFMPEG_PATH` / `FFPROBE_PATH` in
`.env`). Install: `winget install ffmpeg`, `brew install ffmpeg` or
`sudo apt install ffmpeg`. Open a new terminal afterwards so PATH refreshes.

## uv or npm cannot find dependencies

Run `uv sync` in `backend/` and `npm install` in `frontend/`. After a lockfile change,
run them again. If `uv` is missing, install it from the official docs; the backend
needs Python 3.12 (see `backend/.python-version`).

## mypy errors that look unrelated

Run `uv sync` first (stubs come from the dev dependencies). Do not add `type: ignore`
without a comment that explains why.

## Frontend build passes locally but fails in CI

Use Node 22, run `npm ci` instead of `npm install`, and run `npm run typecheck`
before `npm run build`.
