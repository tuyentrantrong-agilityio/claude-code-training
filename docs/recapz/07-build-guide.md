# Recapz build guide (T04, part 2)

How to work in this repository: layout, local setup, conventions, testing and the pull
request flow. Checked against the code on 2026-12-08; the F-01 to F-09 foundation items
are done, so nothing here is a target any more.

## 1. Repository layout

```
backend/                 FastAPI app (Python, uv)
  app/
    api/v1/              routers, one module per area (meetings, ask, follow_ups, ...)
    core/                settings, logging, security, errors
    db/                  engine, session, tenant search_path, models
    jobs/                worker loop and job handlers
    mcp_server/          the /mcp endpoint and its read-only tools (11-mcp.md)
    storage/             storage interface and local disk implementation
    providers/           STT, LLM, embedding, TTS interfaces and adapters (incl. fakes)
    services/            business logic, no FastAPI imports
  migrations/            Alembic: public/ and org/ version folders
  tests/                 unit/, integration/ (needs Postgres), fixtures/
frontend/                React app (Vite, TypeScript, Tailwind)
  src/
    app/                 router, layout, providers
    components/          shared UI (avatar, stamp, switch, modal, empty state, toast)
    features/            one folder per screen (home, meetings, ask, documents, ...)
    lib/                 api client, sse helper, useLoad hook, formatters
  e2e/                   Playwright flows and the E2E backend start script
docs/recapz/             planning docs (numbered)
docker-compose.yml       PostgreSQL with pgvector for local development
docker-compose.prod.yml  single-host stack: db, migrate, api, worker, web (13-deployment.md)
.env.example             the settings you normally change
.env.production.example  production variables (13-deployment.md)
.claude/                 hooks, run-checks skill, reviewer and ui-parity subagents
.github/                 CI workflow, PR template
```

## 2. Local setup

Prerequisites: Git, Docker Desktop, Python 3.12 with `uv`, Node.js 22 with npm, ffmpeg
(decode job, audio tests and the demo data).

```
copy .env.example .env          # PowerShell; or: cp .env.example .env
docker compose up -d db
cd backend
uv sync
uv run python -m app.db.cli migrate   # public schema, then every organization schema
uv run fastapi dev app/main.py  # http://127.0.0.1:8000/api/v1/health
cd ../frontend
npm install
npm run dev                     # http://127.0.0.1:5173
```

The worker: `cd backend && uv run python -m app.jobs.worker`. Demo data and sign-in without
Google: `10-demo.md`.

## 3. Configuration

- All settings come from environment variables, read in `app/core/settings.py`.
- `.env` is never committed; `.env.example` lists the settings you normally change with a
  safe default or an empty value. Tuning settings are only in `settings.py` and
  `13-deployment.md`.
- Provider keys and OAuth secrets exist only in `.env` and in the CI or deploy secrets.

## 4. Conventions

### General
- English in code, comments and docs. Plain ASCII only.
- Commit messages: `<type>: <short description>`, lowercase, imperative, no trailing
  period. Types: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`.
- No AI credit lines in commits or pull requests.

### Backend
- Format and lint with ruff; type-check with mypy (strict for `app/`).
- Routers stay thin: validate input, call a service, map errors to the format in
  `05-api-contract.md`.
- Every query runs inside the request or job tenant scope; never build a schema name
  from user input.
- Times inside a recording are integer milliseconds (`*_ms`).

### Frontend
- TypeScript strict, eslint and prettier.
- Server state through the small `useLoad` hook (`src/lib/useLoad.ts`); no global store.
- Components follow the prototype names and states (empty, processing, incomplete).

## 5. Testing

| Level | Tool | Runs in CI | Notes |
|---|---|---|---|
| Backend unit | pytest | yes | no database, no network |
| Backend integration | pytest + PostgreSQL | yes (service container) | real migrations, tenant isolation |
| Frontend unit | vitest + Testing Library | yes | components and hooks |
| E2E | Playwright | yes (`e2e` job) | 6 flows plus a sign-in setup, against a seeded stack |

- AI providers are replaced by fakes in tests; recorded fixtures live in
  `backend/tests/fixtures/`.
- A bug fix comes with a test that fails before the fix.
- Never change a test only to make it pass; fix the code unless the test is wrong.

## 6. Branches and pull requests

1. Update `recapz-practice`, then create `feat/...`, `fix/...`, `chore/...` or
   `docs/...` from it.
2. Plan the change first (Claude Code plan mode) and keep the plan in the PR description.
3. Run the checks locally (hooks run them on commit and push).
4. Open the PR into `recapz-practice` with `gh pr create --base recapz-practice`.
5. Fill the PR template, including the UI-parity checklist for UI work.
6. The owner merges after a green CI and a review.

Never push directly to `recapz-practice`, `practice` or `main`; never force push a
shared branch.

## 7. Working with Claude Code

- Model use: a stronger model for planning and review, a faster model for coding, the
  smallest model for mechanical edits.
- Start each work item from its row in `06-build-plan.md` and the docs it depends on.
- Ask for a plan first; approve it before code is written.
- Keep CLAUDE.md short: commands, layout, conventions, never-do rules. Longer rules go
  into files that are loaded on demand.
- The reviewer subagent (F-03) reviews each PR diff against this guide; the UI-parity
  subagent compares screens with the prototype.

## 8. Google Cloud setup

Steps for the OAuth client, consent screen, scopes, redirect URIs and test users are in
`08-google-cloud-setup.md`. The setup has not been done against a real Google project yet
(T37 is pending, see `15-status.md`); local work uses the developer sign-in of `10-demo.md`.
