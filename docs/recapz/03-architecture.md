# Recapz architecture and stack (T03)

Status: the MVP parts are built as described (checked against the code on 2026-12-08);
rows marked Proposal below are the parts that are not built yet or still undecided. Scope:
the MVP from `02-requirements.md`, with room for the calendar, the notetaker and live
features.

## 1. Stack

| Layer | Choice | Status |
|---|---|---|
| Backend | Python, FastAPI, Pydantic, SQLAlchemy 2, Alembic | Built |
| Frontend | React, Vite, TypeScript, Tailwind CSS, React Router; server state through a small `useLoad` hook (`frontend/src/lib/useLoad.ts`), no TanStack Query | Built |
| Database | PostgreSQL with `pgvector` | Built |
| Jobs | Worker process reading a jobs table in PostgreSQL (`SELECT ... FOR UPDATE SKIP LOCKED`) | Built |
| Files | Local disk (`LocalStorage`, `STORAGE_DIR`) behind a `Storage` interface; S3-compatible storage is not built | Built (local only) |
| Streaming to browser | Server-Sent Events (Ask answers, processing status; live transcript is deferred) | Built |
| Notetaker (later) | Playwright with Chromium, run by the worker | Proposal |
| Tooling | uv, ruff, mypy, pytest; eslint, prettier, vitest, Playwright for E2E | Built |

Why these: the team already knows Python and PostgreSQL, FastAPI gives async I/O and an
OpenAPI spec for free, and PostgreSQL can hold the jobs, the full-text index and the
vectors, so the MVP needs no extra infrastructure (no Redis, no separate vector store).

## 2. Components

```
+-------------------+        HTTPS / SSE        +----------------------+
|  React web app    | <-----------------------> |  FastAPI API server  |
+-------------------+                           +----------+-----------+
                                                           |
                       +-----------------------------------+-------------+
                       |                    |                            |
               +-------v-------+   +--------v---------+        +---------v--------+
               |  PostgreSQL   |   |  File storage    |        |  Worker process  |
               |  public +     |   |  recordings      |        |  jobs: decode,   |
               |  org schemas  |   |  (disk / S3)     |        |  transcribe,     |
               |  + pgvector   |   +------------------+        |  recap, index    |
               +---------------+                               +---------+--------+
                                                                         |
                                                       +-----------------v-----------+
                                                       |  AI provider adapters        |
                                                       |  STT batch / STT stream /    |
                                                       |  LLM / embeddings / TTS      |
                                                       +------------------------------+
```

- The API server handles auth, CRUD, uploads and Ask. Long work is queued as jobs.
- The worker runs the pipeline stages and, later, the notetaker browser sessions.
- Provider adapters hide each vendor behind one interface per function (T34).

## 3. Multi-organization isolation

The prototype keeps "each organization in its own database file". With PostgreSQL the
proposed equivalent is **one schema per organization**:

- `public` schema: organizations, users, memberships, invites, sessions (identity only).
- `org_<id>` schema per organization: meetings, transcripts, recap items, follow-ups,
  conversations, documents, embeddings, jobs, usage. The audit log table is planned and
  not created yet.
- Each request resolves the organization from the session and sets `search_path` for
  that transaction; the worker does the same per job.
- Alembic runs org migrations for every schema.

| Option | Pros | Cons |
|---|---|---|
| Schema per org (proposed) | Strong separation like the prototype, easy export or delete of one org, no `org_id` on every query | Migrations loop over schemas, more care with connection state |
| Shared tables + `org_id` + row-level security | One migration, simple queries across orgs for admins | A missed filter or policy leaks data; needs RLS tests everywhere |
| Database per org | Closest to the prototype | Too heavy for a practice (connections, backups) |

## 4. Processing pipeline (MVP)

```
upload -> decode -> transcribe -> recap -> index -> ready
             \           \          \        \
              +-----------+----------+--------+--> incomplete (reason, retry stage)
```

1. **upload**: store the file, create the meeting (status processing, stage Uploading).
2. **decode**: ffmpeg to a normalized audio file (mono, fixed sample rate) and duration.
3. **transcribe**: batch STT with diarization and the meeting language; store segments
   (start, end, speaker, text).
4. **recap**: LLM produces summary, follow-ups, key points, chapters, highlights and
   questions as JSON; every timestamp is validated against the segments before saving.
5. **index**: chunk segments, embed, store vectors and full-text data.
6. **ready**: status ready. Any failure stores the stage and reason; retry restarts from
   that stage and replaces its own output (idempotent).

## 5. Ask (hybrid search with citations)

1. Retrieve candidates with PostgreSQL full-text search and pgvector similarity, merge
   the two rankings (reciprocal rank fusion).
2. Send the top chunks, each with meeting id and timestamps, to the LLM with an
   instruction to answer only from them and cite chunk ids.
3. Map cited chunk ids back to meeting and timestamp; drop citations that do not exist.
4. Stream tokens over SSE, then send the final citations event.
5. No relevant chunks: return the "not found" answer without calling the LLM.

## 6. AI provider comparison (to decide)

The proposed choice is in `09-ai-providers.md`: the Deepgram, Anthropic and OpenAI
adapters are built and tested against mocked HTTP, but have not been run with real keys,
and the Vietnamese comparison described below has not been done. Criteria, in order: Vietnamese and English quality, speaker labels,
streaming support (needed later for live), cost per hour of audio or per token, data
retention terms, ease of local testing. Facts below are what to verify on each vendor's
current documentation and pricing page before deciding; no figures are assumed here.

| Function | Candidates | Check before choosing |
|---|---|---|
| STT batch | Deepgram, AssemblyAI, ElevenLabs Scribe, OpenAI transcription API, self-hosted faster-whisper | Vietnamese accuracy on our own sample recordings, diarization for Vietnamese, price per hour, max file size |
| STT streaming (later) | Deepgram, AssemblyAI, ElevenLabs, Blaze (from the prototype) | Vietnamese streaming support, latency, websocket API |
| LLM (recap, Ask) | Claude, DeepSeek, OpenAI | JSON output reliability, Vietnamese quality, price, context size, data use policy |
| Embeddings | OpenAI, Voyage, a local multilingual model (for example bge-m3) | Vietnamese retrieval quality, vector size, cost |
| TTS (later) | ElevenLabs, Blaze, OpenAI | Vietnamese voices, latency |

Proposed way to decide: record two short sample meetings (one English, one Vietnamese),
run them through two or three STT candidates and two LLMs behind the T34 adapters, and
compare transcripts and recaps side by side. Self-hosted Whisper is kept only as a
fallback: it needs a GPU for reasonable speed, which makes deployment harder.

## 7. Security baseline

- Google OAuth with the `openid email profile` scopes for sign-in; calendar scope asked
  separately later.
- Server-side sessions in PostgreSQL, HTTP-only secure cookies, CSRF protection for
  state-changing requests.
- Provider keys and OAuth secrets only in environment variables.
- Refresh tokens (calendar, later) encrypted at rest.
- Org isolation tests: a user of org A gets 404 for every resource of org B.
- Headers, rate limits, account deletion and the threat list: `12-security.md`.

## 8. Local development

- `docker compose` with PostgreSQL (pgvector image); API, worker and web run locally.
- Seed commands: `python -m app.db.cli seed` (one organization and a pending owner invite)
  and `seed-demo` (demo organization with 4 meetings, 2 documents and fake AI).
- `.env.example` lists the settings you normally change; the tuning settings (worker, SSE,
  cleanup, token limits) are in `backend/app/core/settings.py` and `13-deployment.md`. Real
  keys stay out of git.

## 9. Open points

1. Provider choice (section 6): adapters built, real keys not tried yet.
2. Upload limits and retention: defaults exist (`MAX_UPLOAD_MB=500`,
   `RECORDING_RETENTION_DAYS=0`, keep forever); the real values depend on the provider.
3. Staging host for T38: the compose stack is built, no host has run it yet.
