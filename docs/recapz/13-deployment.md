# Deployment and environment configuration (T38)

Status: the stack below is built and reviewed. Not yet run on a real staging host (see
section 10 for what was and was not verified). This is a baseline for a single host, not a
high-availability setup.

## 1. What runs

`docker-compose.prod.yml` starts five services. The dev file `docker-compose.yml` (only a
database) is unchanged and is still the way to develop locally.

| Service | Image | What it does |
|---|---|---|
| `db` | `pgvector/pgvector:pg16` | PostgreSQL with the vector extension. Data in the named volume `pgdata`. Not published on the host. |
| `migrate` | `recapz-backend` | One-shot release step: `python -m app.db.cli migrate` upgrades the public schema and every organization schema, then exits. |
| `api` | `recapz-backend` | `uvicorn app.main:app --proxy-headers`. Waits for `db` (healthy) and `migrate` (`service_completed_successfully`). Recordings in the named volume `storage`. |
| `worker` | `recapz-backend` | Same image, command `python -m app.jobs.worker`. Same dependencies and the same `storage` volume. |
| `web` | `recapz-web` | nginx (non-root) serving the built React app. Proxies `/api` and `/mcp` to `api`, falls back to `index.html` for client routes, and adds security headers to the HTML. The only published port (8080, on 127.0.0.1 by default). |

Why a separate `migrate` service: migrations must finish before any code that expects the
new schema starts, and they must run once per release, not once per API replica. If the
migration fails, the stack stops there: `api` and `worker` never start, and the old
containers keep running if this is an upgrade (see section 7).

Why one backend image: the API, the worker and the migration share all the code. One
build means they can never disagree about the schema or the code version.

The backend image is multi-stage (dependencies installed with `uv sync --frozen --no-dev`
in a builder, copied into a slim runtime), runs as the non-root user `recapz` (uid 10001),
contains ffmpeg and ffprobe, and has a health check on `GET /api/v1/health`.

## 2. Build and run

Prerequisites on the host: Docker Engine with the Compose plugin.

```bash
cp .env.production.example .env.production      # then edit it (section 3)
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
```

This is the one command. It builds both images, starts the database, runs the migrations,
then starts `api`, `worker` and `web`. Check the result:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml ps
curl -fsS http://127.0.0.1:8080/api/v1/health            # {"status":"ok"}
curl -fsS http://127.0.0.1:8080/api/v1/health/ready      # also checks the database
curl -fsS http://127.0.0.1:8080/api/v1/auth/config       # {"dev_login_enabled":false}
```

`--env-file` fills the `${...}` values of the compose file (the database password, the
published port); `env_file` inside the compose file hands the same file to the containers.
Use the same flags for every later `docker compose` command, or export
`COMPOSE_FILE=docker-compose.prod.yml` and `COMPOSE_ENV_FILES=.env.production` once.

Build without starting (what CI does, without the compose file):

```bash
docker build -t recapz-backend backend
docker build -t recapz-web frontend
```

## 3. Environment variables

Secrets come only from the environment: there are none in the images, the compose file or
the repository. `.env.production` is git-ignored; `.env.production.example` holds no real
values. Docker injects the file into the containers at start.

With `APP_ENV=production` the API and the worker refuse to start (the error lists every
problem at once) when:

- `SECRET_KEY` is empty, shorter than 32 characters, has fewer than 8 distinct characters or
  looks like a placeholder (contains `changeme`, `change-me`, `replace`, `placeholder`,
  `example`, `dev-only`, `your-secret`, `change_me`, `your_secret`), or is the development
  key;
- `DEV_LOGIN_ENABLED=true`;
- `PROVIDER_STT_BATCH`, `PROVIDER_LLM` or `PROVIDER_EMBEDDING` is `fake` and
  `ALLOW_FAKE_PROVIDERS` is not `true`;
- `FRONTEND_URL` does not start with `https://`. The session cookie is `Secure` whenever
  `APP_ENV` is not `development`, and a browser drops a Secure cookie that arrives over
  plain http, so sign-in would silently fail. `GOOGLE_REDIRECT_URI` must also be https once
  `GOOGLE_CLIENT_ID` is set.

The rules live in `backend/app/core/settings.py` and are tested in
`backend/tests/unit/test_settings_production.py`. `APP_ENV=staging` or any other value
other than `development` still gets Secure cookies and HSTS, but not these start-up checks;
use `production` for any shared environment.

Legend: R = required in production, O = optional. Defaults are the values used when the
variable is not set.

| Variable | R/O | Default | Meaning |
|---|---|---|---|
| `APP_ENV` | R | `development` | Set `production`. Turns on the checks above, Secure cookies and HSTS. |
| `SECRET_KEY` | R | none (dev key only in development) | Signs OAuth state and CSRF tokens. At least 32 random characters: `openssl rand -hex 32`. Changing it signs everyone out of in-flight sign-ins and invalidates CSRF tokens. |
| `POSTGRES_PASSWORD` | R | none | Password of the database user. The compose file builds `DATABASE_URL` from it; use hex or another URL-safe value: `openssl rand -hex 24`. |
| `POSTGRES_USER` | O | `recapz` | Database user (compose only). |
| `POSTGRES_DB` | O | `recapz` | Database name (compose only). |
| `DATABASE_URL` | O | built by compose | Only set it yourself when running the image outside this compose file (external database). Format `postgresql+asyncpg://user:pass@host:5432/db`. |
| `FRONTEND_URL` | R | `http://localhost:5173` | Public https address of the site; used for sign-in redirects. |
| `CORS_ORIGINS` | R | `["http://localhost:5173"]` | JSON list of allowed browser origins. Set it to the public https origin. |
| `ALLOW_FAKE_PROVIDERS` | O | `false` | `true` lets production use the scripted fake AI providers (demos and smoke tests only). |
| `PROVIDER_STT_BATCH` | R | `fake` | Speech to text for recordings: `deepgram` or `fake`. |
| `PROVIDER_LLM` | R | `fake` | Recaps and Ask: `anthropic` or `fake`. |
| `PROVIDER_EMBEDDING` | R | `fake` | Search and Ask embeddings: `openai` or `fake`. |
| `PROVIDER_STT_STREAM`, `PROVIDER_TTS` | O | `fake` | Not used by the app yet and only have a fake adapter, so `fake` is accepted without the opt-in. |
| `DEEPGRAM_API_KEY` | R if Deepgram | empty | Needed when `PROVIDER_STT_BATCH=deepgram`; a missing key fails fast. |
| `ANTHROPIC_API_KEY` | R if Anthropic | empty | Needed when `PROVIDER_LLM=anthropic`. |
| `OPENAI_API_KEY` | R if OpenAI | empty | Needed when `PROVIDER_EMBEDDING=openai`. |
| `DEEPGRAM_MODEL`, `ANTHROPIC_MODEL`, `OPENAI_EMBEDDING_MODEL` | O | `nova-3`, `claude-haiku-5-5`, `text-embedding-3-small` | Model names. |
| `EMBEDDING_DIMENSIONS` | O | `1536` | Must match the `search_chunks.embedding` column. |
| `PROVIDER_TIMEOUT_SECONDS`, `PROVIDER_MAX_RETRIES`, `STT_TIMEOUT_SECONDS` | O | `60`, `2`, `600` | Provider call limits. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | R for Google sign-in | empty | OAuth client (`08-google-cloud-setup.md`). Without them nobody can sign in, because dev login is off. |
| `GOOGLE_REDIRECT_URI` | R for Google sign-in | `http://localhost:8000/api/v1/auth/google/callback` | `https://<your host>/api/v1/auth/google/callback`; must be listed in the Google console. |
| `DEV_LOGIN_ENABLED` | O | `false` | Must stay `false` in production (start-up refuses `true`). |
| `SESSION_TTL_DAYS`, `INVITE_TTL_DAYS` | O | `14`, `7` | Session and invite lifetime. |
| `STORAGE_DIR` | O | `/data/recordings` in the image | Where recordings and documents are stored; mounted from the `storage` volume. Do not change it in compose. |
| `RECORDING_RETENTION_DAYS` | O | `0` | Delete audio older than this many days; `0` keeps it. |
| `MAX_UPLOAD_MB`, `MAX_DOCUMENT_MB` | O | `500`, `20` | Upload limits enforced by the API. |
| `ALLOWED_UPLOAD_EXTENSIONS`, `ALLOWED_DOCUMENT_EXTENSIONS` | O | see `.env.example` | Allow lists. |
| `CLIENT_MAX_BODY_SIZE` | O | `600m` | nginx request size cap; keep it at or above `MAX_UPLOAD_MB`. |
| `RATE_LIMIT_SIGN_IN_PER_MINUTE` | O | `10` | Per client address; `0` turns the rule off. |
| `RATE_LIMIT_UPLOAD_PER_HOUR` | O | `20` | Per user. |
| `RATE_LIMIT_ASK_PER_MINUTE` | O | `30` | Per user. |
| `RATE_LIMIT_TOKEN_CREATE_PER_HOUR` | O | `10` | Per user. |
| `LOG_LEVEL`, `LOG_FORMAT` | O | `INFO`, `json` | Log level and `json` or `text`. |
| `WORKER_POLL_INTERVAL_SECONDS`, `JOB_MAX_ATTEMPTS`, `JOB_STALE_AFTER_SECONDS` | O | `2`, `3`, `600` | Worker tuning. |
| `FFMPEG_PATH`, `FFPROBE_PATH` | O | `ffmpeg`, `ffprobe` | Already on the PATH in the image. |
| `WEB_BIND`, `WEB_PORT` | O | `127.0.0.1`, `8080` | Host address and port the `web` container is published on (compose only). |
| `RECAPZ_TAG` | O | `local` | Tag of the two images; set it to a release name to keep old images for rollback. |
| `FORWARDED_ALLOW_IPS` | O | `*` in compose | Addresses uvicorn trusts for `X-Forwarded-For`. `*` is safe here because the API port is not published and only the `web` container (which overwrites the header) can reach it. Do not publish the API port with this value. |

The remaining tuning settings (`CLEANUP_*`, `SSE_*`, `DECODE_TIMEOUT_SECONDS`,
`RECAP_MAX_TOKENS`, `ASK_MAX_TOKENS`) keep their defaults from `backend/app/core/settings.py`
and can be added to `.env.production` the same way.

The web container reads `API_UPSTREAM` (default `api:8000`), `DNS_RESOLVER` and
`CLIENT_MAX_BODY_SIZE`; the defaults fit this compose file.

## 4. First run

1. Start the stack (section 2) and check health.
2. Create the first organization and invite its owner. The command makes the organization
   (its own database schema) and a pending owner invite; running it again is safe:

   ```bash
   docker compose --env-file .env.production -f docker-compose.prod.yml run --rm api \
     python -m app.db.cli seed --org "Acme" --owner-email owner@acme.com --owner-name "Ada Owner"
   ```

3. The owner opens the public site and signs in with Google using that exact email. The
   sign-in accepts the invite and makes them the owner. From there the owner invites the
   rest of the team from inside the app.
4. Optional smoke test of the pipeline: upload a short recording and watch the meeting
   reach Ready (the worker runs the job).

`seed-demo` is not available here: it refuses to run unless `APP_ENV=development`, by
design, so demo data cannot land in a production database.

## 5. Putting TLS in front

The `web` container speaks plain http on port 8080 and is published on `127.0.0.1` only.
Terminate TLS in front of it with Caddy, nginx, a cloud load balancer or similar, and forward
`X-Forwarded-For` and `X-Forwarded-Proto`. The web container takes the client address from
`X-Forwarded-For` only when the request comes from a private address (the proxy), so the
per-address sign-in rate limit sees the real client. Turn on HSTS at the proxy for the
site's domain as well; the API already sends it on `/api` and `/mcp`.

Security headers on the HTML (nginx, `frontend/deploy/security-headers.conf`): `nosniff`,
`Referrer-Policy: strict-origin-when-cross-origin`, `X-Frame-Options: DENY`,
`Permissions-Policy`, and a CSP with `default-src 'self'`, `script-src 'self'`,
`style-src 'self' 'unsafe-inline'` (React sets style attributes), `connect-src 'self'`,
`frame-ancestors 'none'`. If a page breaks after a UI change, check the browser console for a
CSP violation before loosening the policy. `/api` and `/mcp` keep the stricter headers the
API sets itself (`12-security.md`).

## 6. Upgrades

```bash
git pull
docker compose --env-file .env.production -f docker-compose.prod.yml up -d --build
```

Compose rebuilds the images, runs `migrate` again (a no-op when nothing changed), and
recreates `api`, `worker` and `web` that changed. To run only the migration, for example
before a risky release:

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml run --rm migrate
```

`migrate` upgrades the public schema, then every organization schema, so a new
organization created later starts at the latest version too.

## 7. Rollback

Code rollback and schema rollback are different things.

- Code only (no migration in the release): check out the previous commit and run the same
  `up -d --build`. Or tag images per release with `RECAPZ_TAG=2026-12-07` and start the old
  tag again.
- A release with a migration: the migrations are forward-only in this project (no
  `downgrade` is run by the release step). The safe path is to restore the database backup
  taken before the upgrade (section 8) together with the previous code. Take a backup
  before every upgrade that contains a migration; check `backend/migrations/` in the diff.
- If `migrate` fails, `api` and `worker` do not start. Read its log
  (`docker compose ... logs migrate`), fix the cause and run `up -d` again. A migration
  that failed halfway leaves its transaction rolled back in PostgreSQL (DDL is
  transactional), so repeating it is safe. Organization schemas are upgraded one by one;
  re-running continues where it stopped.

Writing an explicit down-migration plan per release is left for later.

## 8. Backups

PostgreSQL (logical dump, safe while running):

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T db \
  sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > recapz-$(date +%F).dump
```

Restore into an empty database (stop `api` and `worker` first):

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml exec -T db \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists' < recapz-2026-12-07.dump
```

Storage volume (recordings and uploaded documents), as a tar archive:

```bash
docker run --rm -v recapz-prod_storage:/data:ro -v "$PWD":/backup alpine \
  tar czf /backup/recapz-storage-$(date +%F).tar.gz -C /data .
```

Restore by extracting into the same volume with a matching `docker run ... tar xzf`. The
database and the storage volume belong together: back both up at the same time, and restore
both from the same time. Copy the files off the host (object storage, another machine);
a backup on the same disk does not protect against losing the disk. Test a restore on a
spare host now and then. Keep `.env.production` in a password manager, not in the backup.

## 9. Logs

Both the API and the worker write JSON lines to stderr (`LOG_FORMAT=json`, T39), one object
per line with `request_id`, `meeting_id`, `job_id` and `org` when known. Docker collects
them (json-file driver, 10 MB times 5 files per container, so disk use is bounded):

```bash
docker compose --env-file .env.production -f docker-compose.prod.yml logs -f api worker
docker compose ... logs --since 1h api worker | grep <meeting id>
```

To ship logs elsewhere, change the `logging` driver in the compose file (for example
`journald`, `fluentd` or a cloud driver). The logs hold ids and status codes, never tokens or
meeting text; the OAuth callback query still appears in access logs of the proxy in front,
so strip query strings there (`12-security.md`, section 7).

## 10. Deploy to a single VM (walkthrough)

1. Create a Linux VM (Ubuntu 22.04 or newer, 2 vCPU and 4 GB RAM is enough for a small
   team) and a DNS name pointing to it. Open ports 22, 80 and 443 only.
2. Install Docker Engine and the Compose plugin
   (https://docs.docker.com/engine/install/), and Git.
3. Clone the repository and check out the branch to deploy.
4. `cp .env.production.example .env.production`, then set `SECRET_KEY`
   (`openssl rand -hex 32`), `POSTGRES_PASSWORD` (`openssl rand -hex 24`), the public
   `FRONTEND_URL` and `CORS_ORIGINS`, the real provider keys, and the Google client values
   with `GOOGLE_REDIRECT_URI=https://<host>/api/v1/auth/google/callback`. Then
   `chmod 600 .env.production`.
5. Run the one command from section 2. Check `ps` and the health URLs.
6. Install Caddy on the VM and give it two lines (it fetches and renews the certificate by
   itself):

   ```
   recapz.example.com {
       reverse_proxy 127.0.0.1:8080
   }
   ```

7. Create the organization and owner invite (section 4), then sign in at the public URL.
8. Schedule the backups of section 8 (cron or a systemd timer) and copy them off the VM.
9. Upgrade later with section 6. Containers restart on their own after a reboot
   (`restart: unless-stopped`), and Docker starts on boot.

For a quick demo without real providers: set `ALLOW_FAKE_PROVIDERS=true` and the three
providers to `fake`. Sign-in still needs Google (dev login stays off), and the transcripts
are scripted samples.

## 11. What was verified

- Reviewed and unit tested: the production settings rules
  (`backend/tests/unit/test_settings_production.py`), the compose file (`docker compose
  config` resolves), the nginx template and the Dockerfiles.
- CI job `docker-build` builds both images on every pull request so the Dockerfiles cannot
  rot.
- Not done in the build environment: the images were not built and the stack was not
  started, because the sandbox could not reach any container registry (base images could not
  be pulled). Treat the first run on a real host as the real test and fix findings in a
  follow-up.

## 12. Left for later

- A staged pipeline that pushes images to a registry and deploys on merge (today the build
  and deploy are manual on the host).
- Down-migrations and a documented rollback per release.
- A shared rate-limit store and several API replicas (`12-security.md`, section 3).
- Dependency and image scanning in CI.
- Automated backups and restore tests.
