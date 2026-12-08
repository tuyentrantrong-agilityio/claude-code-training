# Recapz project status

As of 2026-12-08. Everything here was checked against the code, the tests and the docs in
this repository. PR numbers are only given where a doc records them: the only one is PR #40
(planning docs, `06-build-plan.md`). The git history and the GitHub pull requests are not
part of the repository checkout, so other numbers are left out on purpose.

## 1. Summary

The offline MVP is built and works end to end on fake AI providers: sign in, upload, decode,
transcript, recap, report page, follow-ups, Ask with citations, documents, access tokens, the
MCP server, account deletion, an owner page for invites and roles, security and logging
baselines and a deployable Docker stack. Real AI providers and real Google sign-in have not
been tried with real credentials. The Google Meet bot and everything that depends on it is
deferred after the wrap-up feedback of December 2026.

## 2. Milestones

Work item numbers (T01 to T45) are from `backlog.md`; the milestone table is in
`06-build-plan.md`.

| Milestone | Status | What is done | What is left |
|---|---|---|---|
| M0 Planning | Done | Feature inventory (01), requirements (02), architecture (03), data model (04), API contract (05), build plan and guide (06, 07); merged in PR #40 | Nothing |
| M1 Foundation | Done, except T37 | Repository skeleton, CI (backend, frontend, docker-build, e2e jobs), pre-commit, PR template, Claude Code setup (hooks, run-checks skill, reviewer and ui-parity subagents), database with one schema per organization and migrations, job runner, app shell, Google sign-in code with invitations, sessions, CSRF and roles, seed commands | T37: create the Google Cloud project and try real Google sign-in (`08-google-cloud-setup.md`) |
| M2 Offline MVP | Done, with two partial screens | Provider interfaces, fake adapters and usage recording (T34), storage, decode and retention (T33), job reliability and Retry (T35), meetings list, upload and live stage updates (T11), transcription with speakers and language (T12, T42), recap generation with validated timestamps (T13), report page with Recap, Transcript and People tabs (T14), search index (T36), Ask with hybrid search, streaming and validated citations (T15), documents for Ask (T43), follow-ups page (T16), Home (T17) | Follow-ups "Suggested" tab, Home "Up next" and agenda draft (both need calendar or suggestions); HNSW index (needs a fixed embedding size) |
| M3 Hardening | Done, except the staging deploy | Logging with request, meeting and job ids and an owner jobs API (T39), security baseline: headers, rate limits, CSRF sweep, isolation sweep, account deletion (T40), Docker stack with migrate on release (T38), test suites and E2E (T45), this documentation pass (T30) | Run the stack on a real host (`13-deployment.md`); privacy note for users |
| M4 Calendar and notetaker | Deferred | Nothing built | T18 calendar sync not started; T19, T20, T21, T41 deferred; T44 out |
| M5 Organize, share, admin | Partly done | MCP server and access tokens (T24b), transcript and recap downloads (part of T23), owner page with invites, roles and removal (part of T26) | Folders (T22), share links (T23), webhooks (T24), Your week (T25), admin organizations, devices and audit log (T26), provider settings and usage limits (T27); Slack (T24a) is phase 2 |
| M6 Stretch | Deferred | Nothing built | T28 live interpreter, T29 desktop recorder |

Test and check results on 2026-12-08: backend 497 tests passed with 96% statement coverage
(threshold 92%); frontend 168 tests passed (coverage 87.9 / 78.2 / 86.9 / 90.9 against
thresholds 84 / 74 / 83 / 87); all `run-checks` steps passed; the Playwright suite passed
(7 tests: one sign-in setup and six flows). See `docs/claude/testing.md`.

## 3. What is deferred or out, and why

Scope was narrowed by the wrap-up feedback (December 2026), see `02-requirements.md`.

| Item | Status | Why |
|---|---|---|
| Google Meet bot (T20) and what depends on it: calendar auto-join (T19), incomplete recordings (T21), live transcription and Live Ask (T41) | Deferred | The hardest part and the highest risk; postponed by the feedback. Kept listed, not deleted. Google Meet only |
| Live interpreter (T28), desktop recorder (T29) | Deferred | Stretch items that depend on the same hard parts; desktop is a planned client whose stack may differ |
| Zoom and Teams support (T44) | Out for now | No Zoom developer account; the bot targets Google Meet only |
| Slack (T24a) | Phase 2 | Moved out of the current scope by the feedback |
| Browser extension | Planned, to confirm | A later client; the API contract is kept client-neutral |

## 4. Known limitations

- **Fake providers by default.** Speech to text, the LLM and embeddings run on scripted fakes
  unless keys are configured. The fake transcript ignores the audio and returns a sample
  conversation sized to the file length, so demo transcripts are not real transcriptions.
- **Real providers not yet tried with real keys.** The Deepgram, Anthropic and OpenAI
  adapters exist and are tested against mocked HTTP only. Vietnamese transcription quality
  and recap quality are unknown, and the provider comparison in `09-ai-providers.md` has not
  been run. Costs in that doc are list-price arithmetic.
- **Google OAuth setup (T37) pending.** The sign-in code is tested with a fake Google client.
  Local demos use the developer sign-in, which only works with `APP_ENV=development`.
- **In-process rate limiter.** Counters live in each API process: with several instances the
  limits multiply and a restart clears them (`12-security.md`).
- **No audit log.** There is no audit table, so account deletion, role changes and token use
  are not recorded.
- **No OCR.** Scanned PDFs and images without a text layer fail with "No text found in this
  file" and are not indexed.
- **Search is an exact scan.** The embedding column has no fixed size and no HNSW index, which
  is fine for a small team and slow for a large archive.
- **Not run on a host.** The Docker stack was reviewed and unit tested but never started in
  the build environment (`13-deployment.md`, section 11).
- **No user privacy notice.** The UI does not tell users that recordings and text go to
  third-party AI providers once real providers are on.
- **Claude Desktop MCP steps untested.** Written from public docs (`11-mcp.md`).
- **Placeholders in the app.** Calendar, Folders, Connections, Your week, Interpreter and
  Desktop app show "Coming soon"; Share and the Push buttons are disabled.

## 5. Recommended next steps, in order

1. **Run real providers with keys (Deepgram and Anthropic).** Put the keys in a local
   `.env`, set `PROVIDER_STT_BATCH=deepgram` and `PROVIDER_LLM=anthropic`, check each with
   `uv run python -m app.providers.smoke`, then upload one English and one Vietnamese
   recording and compare transcripts and recaps (`09-ai-providers.md`). Embeddings
   (`PROVIDER_EMBEDDING=openai`) are a third key (OpenAI); use new uploads for the trial,
   because meetings and documents indexed with fake vectors are ignored by real search
   (`10-demo.md`, section 3). Decide the provider choice and fix the embedding size afterwards.
2. **T37 Google OAuth.** Follow `08-google-cloud-setup.md`, put the client values in `.env`,
   and sign in with an invited Google account on a local run.
3. **Deploy to a staging VM with `13-deployment.md`.** Use the single-VM walkthrough, with
   HTTPS in front, real providers and Google sign-in, then take the first backup.
4. **Then the deferred Meet bot track** (T20 first; T19, T21 and T41 depend on it), only when
   the team picks it up again.

Smaller follow-ups that can go in between: the user privacy note (`12-security.md`), an
HNSW index after the embedding size is fixed, and a shared rate-limit store before running
more than one API instance.
