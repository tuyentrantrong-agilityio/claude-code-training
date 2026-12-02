# Backend

- Stack: FastAPI, SQLAlchemy async, Alembic, PostgreSQL (one schema per organization).
- Database: `docker compose up -d db` from the repository root.
- From `backend/`: `uv sync`, `uv run fastapi dev app/main.py`.
- Checks: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
  `uv run pytest`.
- Routers stay thin; logic lives in `app/services`.
- Every organization query runs inside the tenant scope; never build a schema name from
  user input.
- Times inside a recording are in milliseconds (`*_ms`).
- Errors follow the format of `docs/recapz/05-api-contract.md`.
