# Recapz practice

Recapz is a meeting notetaker in the style of Read AI. You upload a recording; Recapz
transcribes it, writes a recap (summary, follow-ups, key points, chapters), and lets you ask
questions across your meetings and reference documents, with answers that cite the exact
moment or page. It was rebuilt as a practice project after the Claude Code training from a
design prototype: https://claude.ai/artifact/5dS2kuzsPwZsnydb4Aj2Ji

## Status and scope

Details in [docs/recapz/15-status.md](docs/recapz/15-status.md); scope in
[docs/recapz/02-requirements.md](docs/recapz/02-requirements.md). Scope is Google Meet only,
web client now.

- **Done**: Google sign-in by invitation (developer sign-in for local demos), upload and
  processing pipeline, transcript, recap, report page, follow-ups, Home, Ask with citations
  (also scoped to one meeting), documents for Ask, transcript and recap downloads, access
  tokens and the read-only MCP server, account deletion, owner page for invites and roles,
  logging, security baseline, Docker deployment stack, unit, integration and E2E tests.
- **Partial**: Follow-ups "Suggested" tab, Home "Up next", share and push buttons are
  placeholders.
- **Deferred**: Google Meet bot and what depends on it (calendar auto-join, incomplete
  recordings, live transcription), live interpreter, desktop recorder.
- **Phase 2**: Slack. **Out for now**: Zoom and Teams.
- **Not started**: calendar sync, folders, share links, webhooks, Your week, admin provider
  settings and audit log.

## Architecture

```mermaid
flowchart LR
  Browser --> Web["web (Vite or nginx)"]
  Web -->|/api| API["API (FastAPI)"]
  MCP["MCP clients (Claude Code, Claude Desktop)"] -->|/mcp| API
  API --> DB[("PostgreSQL + pgvector")]
  Worker["Worker (jobs)"] --> DB
  Worker --> Providers["AI providers (speech to text, LLM, embeddings)"]
  API --> Providers
```

The API handles auth, uploads and Ask and queues jobs in PostgreSQL. The worker runs decode,
transcribe, recap and index. Each organization has its own database schema. Details:
[docs/recapz/03-architecture.md](docs/recapz/03-architecture.md).

AI providers: every function defaults to `fake` (scripted, deterministic, no network), so the
demo, the tests and CI never call a paid service. Real adapters (Deepgram, Anthropic, OpenAI)
exist but have not been run with real keys. See
[docs/recapz/09-ai-providers.md](docs/recapz/09-ai-providers.md).

## Quick start (local development)

Needs Docker, Python 3.12 with `uv`, Node.js 22 and ffmpeg.

```
cp .env.example .env
docker compose up -d db
cd backend
uv sync
uv run python -m app.db.cli migrate
uv run fastapi dev app/main.py                 # API on http://127.0.0.1:8000
uv run python -m app.jobs.worker               # second terminal, runs the jobs
cd ../frontend
npm install
npm run dev                                    # http://localhost:5173
```

Signing in needs either Google ([08](docs/recapz/08-google-cloud-setup.md)) or the developer
form (`DEV_LOGIN_ENABLED=true`, development only).

## Run the demo

No Google account and no AI keys needed: seed demo data, sign in with the developer form and
follow the click-through script in [docs/recapz/10-demo.md](docs/recapz/10-demo.md).

## Checks and E2E

- All checks: run the `run-checks` skill, or `bash .claude/skills/run-checks/scripts/run_checks.sh`
  (backend ruff, format, mypy, pytest; frontend format, lint, typecheck, test, build).
  Integration tests need PostgreSQL with pgvector; set `RECAPZ_TEST_DB` to a private
  database name on a shared server.
- Coverage: `uv run pytest --cov` in `backend/`, `npm run test:coverage` in `frontend/`.
- End to end: from `frontend/`, `npx playwright install --with-deps chromium`, then
  `npm run e2e`. It needs the database `recapz_e2e` with the `vector` extension, ffmpeg, uv
  and free ports 8000 and 5173. Setup and variables (`E2E_DATABASE_URL`, `E2E_CHROME_PATH`):
  [docs/claude/testing.md](docs/claude/testing.md).

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/recapz/01-feature-inventory.md](docs/recapz/01-feature-inventory.md) | Screens, states and data of the prototype |
| [docs/recapz/02-requirements.md](docs/recapz/02-requirements.md) | Scope, roles, user flows, rules |
| [docs/recapz/03-architecture.md](docs/recapz/03-architecture.md) | Stack, components, pipeline, isolation |
| [docs/recapz/04-data-model.md](docs/recapz/04-data-model.md) | Tables, columns, migrations |
| [docs/recapz/05-api-contract.md](docs/recapz/05-api-contract.md) | REST, SSE and MCP endpoints, error format |
| [docs/recapz/06-build-plan.md](docs/recapz/06-build-plan.md) | Milestones and work items with status |
| [docs/recapz/07-build-guide.md](docs/recapz/07-build-guide.md) | Repository layout, setup, conventions, PR flow |
| [docs/recapz/08-google-cloud-setup.md](docs/recapz/08-google-cloud-setup.md) | Google OAuth client setup (not yet done for real) |
| [docs/recapz/09-ai-providers.md](docs/recapz/09-ai-providers.md) | Provider proposal, prices, cost per meeting |
| [docs/recapz/10-demo.md](docs/recapz/10-demo.md) | Run the demo locally, click-through script |
| [docs/recapz/11-mcp.md](docs/recapz/11-mcp.md) | Use Recapz from Claude Code or Claude Desktop |
| [docs/recapz/12-security.md](docs/recapz/12-security.md) | Headers, rate limits, CSRF, isolation, account deletion |
| [docs/recapz/13-deployment.md](docs/recapz/13-deployment.md) | Docker stack, environment variables, upgrades, backups |
| [docs/recapz/14-user-guide.md](docs/recapz/14-user-guide.md) | How members and owners use the app |
| [docs/recapz/15-status.md](docs/recapz/15-status.md) | Status, limitations, next steps |
| [docs/recapz/backlog.md](docs/recapz/backlog.md) | Task list T01 to T45 with status tags |
| [docs/recapz/examples/.mcp.json](docs/recapz/examples/.mcp.json) | Project-scope MCP config example |
| [CLAUDE.md](CLAUDE.md) | Rules for Claude Code in this repository |
| [docs/claude/workflow.md](docs/claude/workflow.md) | Sources of truth, work item flow, conventions, settings levels |
| [docs/claude/backend.md](docs/claude/backend.md) | Backend commands, logging and debugging |
| [docs/claude/frontend.md](docs/claude/frontend.md) | Frontend commands and conventions |
| [docs/claude/testing.md](docs/claude/testing.md) | Test layers, fakes, coverage, E2E setup |

## Branches

- `recapz-practice`: base branch. Work happens on `feat/`, `fix/`, `chore/` or `docs/`
  branches created from it and is merged back by pull request.
- `practice`: the Claude Code course work, unchanged.

The course examples are kept under `archive/claude-code-course/` for reference; they are not
part of Recapz and are not run by this branch.
