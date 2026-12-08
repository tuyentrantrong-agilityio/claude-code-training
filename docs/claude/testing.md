# Testing

Run everything with the `run-checks` skill; it needs PostgreSQL for integration tests
(`docker compose up -d db`). Without it those tests are skipped, which is fine for a
quick run but not before a pull request. The skill does not run the Playwright suite or
coverage; run those as shown under "How to run".

Rules:

- Tests never call paid AI providers; use the fake adapters and recorded fixtures.
- Never change a test only to make it pass; fix the code unless the test is wrong.
- Format failures: run `uv run ruff format .` or `npm run format`, and say so.
- Hook tests: `python3 -m pytest .claude/hooks`.
- Failure help: `.claude/skills/run-checks/references/troubleshooting.md`.

## Layers

| Layer | Where | Covers | Needs |
| --- | --- | --- | --- |
| Backend unit | `backend/tests/unit` | Pure logic, adapters against `httpx.MockTransport`, settings, security helpers | nothing |
| Backend integration | `backend/tests/integration` | API through `ASGITransport`, the worker, tenancy, SQL, migrations | PostgreSQL + pgvector, ffmpeg for audio tests |
| Pipeline with sample audio | `backend/tests/integration/test_pipeline_sample_audio.py` | upload, decode, transcribe, recap, index, ready | same as integration |
| Frontend unit and component | `frontend/src/**/*.test.ts(x)` (vitest, jsdom) | Components, hooks, API client, parsing; the API is mocked | node |
| End to end | `frontend/e2e` (Playwright, TypeScript) | Real browser, real API and worker, real database | PostgreSQL + pgvector, ffmpeg, uv, a Chrome |

## Fakes and no network

- Providers (speech to text, LLM, embeddings, text to speech) default to `fake`
  (`backend/app/providers/fakes.py`). The fakes are deterministic and never touch the
  network. The fake speech to text ignores what is in the audio and returns a scripted
  conversation sized to the file length, so audio fixtures test the pipeline, not
  recognition.
- Real adapters are tested against `httpx.MockTransport` with recorded-style responses.
- Sample audio is generated in the test (`make_tone_wav`: 440 Hz tone plus silence), so
  there are no binary fixtures. The decode step uses the real ffmpeg; those tests skip
  only when ffmpeg or ffprobe is missing (CI installs it).
- E2E starts the API and worker with the fake providers and empty API keys.

### Network guard

`backend/tests/conftest.py` applies two layers to every backend test:

1. `pytest_configure` forces `PROVIDER_*=fake` and empties the three API keys in the
   environment, whatever the shell or `.env` says.
2. The autouse fixture `network_guard_active` (`backend/tests/network_guard.py`) fails any
   test that tries to reach `api.deepgram.com`, `api.anthropic.com` or `api.openai.com`
   (and their subdomains). It patches the real httpx transports, `socket.create_connection`,
   `socket.socket.connect` / `connect_ex` and `socket.getaddrinfo`. `httpx.MockTransport`
   and localhost are not affected. Blocked calls raise `BlockedNetworkCall` and are also
   recorded, so a test that swallows the exception still fails at teardown.

`backend/tests/unit/test_network_guard.py` proves the guard trips. If you add a provider
host, add it to `BLOCKED_HOSTS`. A test that must exercise a real adapter uses
`httpx.MockTransport`; never switch the guard off.

## Coverage

Measured on 2026-12-07 and measured again with the same result on 2026-12-08 (497 backend
tests, 168 frontend tests) with the full suite and a database:

| Suite | Measured | Threshold (fails below) |
| --- | --- | --- |
| Backend (`app`, statements) | 96% | 92% (`fail_under` in `backend/pyproject.toml`) |
| Frontend statements / branches / functions / lines | 87.9 / 78.2 / 86.9 / 90.9 | 84 / 74 / 83 / 87 (`vite.config.ts`) |

The thresholds sit a few points below the measurement so they catch drops, not noise. Raise
them when coverage rises durably; never lower them to get a change through. Backend
coverage uses `concurrency = ["greenlet", "thread"]`, otherwise SQLAlchemy async code is
reported as untested. The backend threshold only holds when the integration tests run, so
it is enforced in CI (with PostgreSQL), not by `run_checks.sh`. CI prints the summary in the
job log.

## How to run

Backend, from `backend/` (set `RECAPZ_TEST_DB` to a private database name if you share the
server):

```
uv run pytest                                 # all, skips integration without a database
uv run pytest tests/unit                      # unit only
uv run pytest --cov --cov-report=term         # with coverage and the threshold
```

Frontend, from `frontend/`:

```
npm run test                                  # vitest
npm run test:coverage                         # with coverage and thresholds
```

End to end, from `frontend/`:

```
npx playwright install --with-deps chromium   # once
npm run e2e
```

Playwright starts everything itself (`playwright.config.ts`): `e2e/support/start-backend.sh`
wipes and migrates the `recapz_e2e` database, runs `seed-demo`, starts the worker and the
API on port 8000 with `DEV_LOGIN_ENABLED=true` and fake providers, and Vite starts on port
5173. Before the first run:

- PostgreSQL with pgvector must be up, and the database must exist:
  `CREATE DATABASE recapz_e2e OWNER recapz;` then `CREATE EXTENSION vector;` in it.
  Override the URL with `E2E_DATABASE_URL` (the database name must end in `_e2e`, the reset
  refuses anything else).
- ffmpeg, ffprobe and `uv` on the PATH, and `uv sync` done in `backend/`.
- Ports 8000 and 5173 free.
- To use a system Chrome instead of the downloaded Chromium: `E2E_CHROME_PATH=/usr/bin/google-chrome`
  (or `E2E_CHROME_CHANNEL=chrome`).

The HTML report is in `frontend/playwright-report` (`npx playwright show-report`). Flows
covered: home, report tabs, ticking a follow-up, Ask with a meeting and a document
citation (the document opens with the cited section marked), Retry of an incomplete
meeting, creating and revoking an access token. The suite signs in once (`auth.setup.ts`)
and reuses the session. The tests run in order on one database; Retry changes the data it
uses, and every run starts from a freshly seeded database.

In CI the `e2e` job runs the suite and uploads `playwright-report` and `test-results` as an
artifact when it fails.

## When to add which test

- Pure function, parser, formatter, settings rule: unit test.
- New or changed API route, SQL, tenancy, authorization, worker job: backend integration
  test (use the helpers in `tests/integration`); include the 401/403/404 cases.
- A change in the upload to ready path (decode, STT, recap, index): extend the pipeline test
  with sample audio.
- New adapter for an AI provider: unit test with `httpx.MockTransport`; never a live call.
- React component or hook behavior: vitest with a mocked API.
- A user-visible flow that crosses the page, API and worker, or a bug that only shows in a
  real browser: add a Playwright flow, keep it to the main path, and use roles and labels
  for selectors. Do not duplicate what a unit test already proves.
- A bug fix: add the smallest test that failed before the fix.
