# Security and privacy baseline (T40)

Status: implemented as described. This is a baseline for the practice project, not a
security review or a penetration test.

## 1. What T40 covers

| Area | What is in place | Where |
|---|---|---|
| Security headers | `nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`, CSP, `Permissions-Policy`, HSTS outside development, on every response including errors, preflight and `/mcp` | `app/core/security_headers.py` |
| Rate limiting | In-process limits on sign-in, uploads, Ask and token creation; `429 rate_limited` with `Retry-After` | `app/core/ratelimit.py`, `app/api/deps.py` |
| Cookies and CSRF | Session cookie `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` outside development; CSRF header on every state-changing route | `app/api/v1/auth.py`, `app/api/deps.py` |
| Organization isolation | One schema per organization; sweep test over every GET route with an id | `tests/integration/test_authorization_sweep.py` |
| Account deletion | `DELETE /me` and a "Delete account" section on the tokens settings page | `app/services/accounts.py` |
| Logging hygiene | Test that sign-in and MCP calls leave no secrets or content in the logs | `tests/integration/test_log_hygiene.py` |

Items of T40 that earlier work items already delivered: personal access tokens are stored
as SHA-256 hashes only (`11-mcp.md`), session ids are stored as hashes, and provider keys
live in environment variables.

## 2. Security headers

Added by one ASGI middleware, outermost, so streaming responses (audio Range answers with
status 206, downloads, Server-Sent Events) pass through untouched; only headers are added.
A header that a route already set is not repeated (the document download sets `nosniff`
itself). Unhandled exceptions are answered by a handler that adds the same headers and
returns `500 internal_error` without details.

- `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on `/api` and
  `/mcp`. Other paths (the generated `/docs` pages) only get `frame-ancestors 'none'`,
  because those pages load their own scripts.
- `Strict-Transport-Security: max-age=31536000; includeSubDomains` only when `APP_ENV` is
  not `development`. Serve the API over HTTPS before turning that on for a real domain.
- The web app (React) is served separately. In the production stack the `web` container
  (nginx) adds its own headers to the HTML (CSP, `nosniff`, frame and referrer rules,
  `frontend/deploy/security-headers.conf`, see `13-deployment.md` section 5). Any other host
  that serves `frontend/dist` has to set them itself.

## 3. Rate limiting

Fixed window per key, kept in a dictionary in the API process. Limits are settings (see
`.env.example`); defaults and routes are listed in `05-api-contract.md`.

- Sign-in rules are per client address. Behind a reverse proxy run uvicorn with
  `--proxy-headers` (and `--forwarded-allow-ips` for the proxy) so the address is the
  client's, not the proxy's. The app never trusts `X-Forwarded-For` by itself.
- Per-user rules run after the CSRF check, so a forged cross-site request cannot use up
  someone's quota.
- The upload rule runs after the request body has been received (FastAPI parses the
  multipart form first), so it limits how many uploads are accepted, not how many bytes
  arrive. Cap request size at the reverse proxy as well.
- **The limiter is per instance.** With N API instances the effective limit is N times the
  configured one, and a restart clears the counters. A shared store (a PostgreSQL table or
  Redis) is the next step when the API runs on several instances; the `RateLimiter.hit`
  interface is small so it can be swapped.

## 4. Cookies and CSRF review

- Session cookie `recapz_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when
  `APP_ENV` is not `development`, max age from `SESSION_TTL_DAYS`. Sign-out and account
  deletion clear it with the same flags. The OAuth state cookie uses the same flags with a
  narrow path.
- CSRF token: HMAC of the session id with the secret key, returned by `GET /me` and sent
  in `X-CSRF-Token`. `tests/integration/test_csrf_sweep.py` reads every non-GET route under
  `/api/v1` from the OpenAPI schema and checks that a request without the header (and one
  with a wrong header) gets `403 csrf_failed`. That covers DELETE routes and the token
  routes. No route needed a fix.
- Documented exemptions: `POST /auth/dev-login` (no session yet; disabled unless
  `APP_ENV=development`) and `GET /auth/google/callback` (a GET, protected by the signed
  state cookie and the `state` parameter). The MCP endpoint has no cookies; it uses a
  bearer token.
- CORS allows only the origins in `CORS_ORIGINS`, with credentials.

## 5. Authorization sweep

`tests/integration/test_authorization_sweep.py` builds the list of GET routes with a path
parameter from the OpenAPI schema, creates a meeting, a shared document and a conversation
in organization A, and checks that a user of organization B gets `404` with the matching
`*_not_found` code on every route (and that the owner does not). A second test checks
private documents of a colleague in the same organization. A route whose parameter name is
not known to the test fails the build until it is added, or listed in `NOT_GENERATED` with
a reason (the list is empty today).

## 6. Account deletion and privacy

Behaviour is in `05-api-contract.md` ("Account deletion"). In short: sessions, tokens,
memberships, private documents (with files) and Ask conversations are removed; meetings the
user uploaded and documents shared with the organization stay and show "Former member"; the
user row is anonymized and cannot sign in. The only owner of an organization cannot delete
the account (`409 last_owner`).

- The steps run organization by organization, then the account in one transaction, and a
  retry after a failure is safe. Stored files are removed after the commit.
- Not done: there is no audit log table, so nothing is recorded (planned with
  `/admin/audit`). Deleting an organization as a whole, and exporting a user's data, are
  not implemented. Names that people say in a transcript stay in the transcript text.
- Third-party AI providers (speech to text, language model, embeddings) receive meeting
  audio, transcripts, document text and questions when they are configured. A privacy note
  for users, with the provider list and their data-use terms, is still to be written
  (`09-ai-providers.md` lists the candidates).

## 7. Logging hygiene

No route or service logs tokens, cookies, `Authorization` values, transcript text or
document text; log lines carry ids, job kinds and status codes (`providers/_http.py` logs
only status and request id). `test_log_hygiene.py` runs a Google sign-in, a dev-login,
Ask (working and failing) and several MCP calls with debug logging on, and fails if a
session cookie, OAuth state cookie, CSRF token, bearer token or a transcript or document
phrase appears in any log record. It was checked to fail when a token is logged.

Left outside the app: uvicorn's access log prints the request path and query string, and
the OAuth callback query holds the one-time `code` and `state`. Keep access logs private or
strip query strings at the proxy.

## 8. Threats considered

| Threat | Mitigation now | Left for later |
|---|---|---|
| Cross-org access | One schema per organization, tenant scope on every query, sweep tests | Row-level policies as a second layer |
| CSRF | Header token on all state-changing routes, `SameSite=Lax`, CORS allow list, sweep test | Origin header check |
| Token leakage | Tokens and session ids stored as hashes, shown once, revocable, 30 or 90 day expiry choice, log test | Scopes per token, secret scanning of logs in production |
| Brute force | Per-address sign-in limit, 256-bit random tokens and session ids, signed state | Limit on failed MCP token attempts, account lockout alerts |
| File upload abuse | Extension allow list, size limits, content sniffing for pdf, docx and text (documents; recordings are checked by extension and size, then decoded by ffmpeg), files stored outside the web root, `nosniff` on downloads, upload rate limit, request size cap in the nginx `web` container | Antivirus scan, per-organization storage quota |
| Prompt injection from documents into Ask | The model gets only passages the asking user may see plus the question, has no tools and cannot change data, so injected text can at most distort that user's own answer; cited labels are checked against the passages; MCP tools are read only | Instruct the model to treat passages as data, test with hostile documents, strip or flag instruction-like text |
| Brute force on shared deployments | In-process limiter | Shared limiter store (section 3) |
| Data kept after leaving | Account deletion | Audit log, organization deletion, data export |

## 9. Left for later

- Shared rate limit store for several instances (PostgreSQL or Redis).
- Audit log (`/admin/audit`) and recording account deletion in it.
- Privacy note for users about third-party AI providers, and a retention and deletion
  policy page (the audio retention setting exists, see `RECORDING_RETENTION_DAYS`).
- Encryption at rest for refresh tokens when calendar sign-in is added (not planned yet); today no
  third-party refresh tokens are stored.
- TLS in front of the `web` container (a manual step, `13-deployment.md` section 5). The
  nginx image already sets the HTML security headers and caps the request size
  (`CLIENT_MAX_BODY_SIZE`).
- Dependency and image scanning in CI.
