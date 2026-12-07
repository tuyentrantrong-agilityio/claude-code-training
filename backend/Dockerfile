# syntax=docker/dockerfile:1
# One image for the API, the worker and the one-shot migrate job (the command differs).
# Build context: backend/    docker build -t recapz-backend backend

ARG PYTHON_VERSION=3.12

FROM python:${PYTHON_VERSION}-slim AS builder
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN pip install --no-cache-dir "uv>=0.5"
WORKDIR /app
# Dependencies first: this layer is cached until pyproject.toml or uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY alembic.ini ./
COPY migrations ./migrations
COPY app ./app
RUN uv sync --frozen --no-dev

FROM python:${PYTHON_VERSION}-slim AS runtime
# ffmpeg also provides ffprobe; the decode job needs both.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 recapz \
    && useradd --system --uid 10001 --gid recapz --home-dir /app --shell /usr/sbin/nologin recapz \
    && mkdir -p /data/recordings \
    && chown -R recapz:recapz /data
ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    STORAGE_DIR=/data/recordings
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder --chown=recapz:recapz /app /app
USER recapz
VOLUME ["/data/recordings"]
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)"]
# Default command: the API. The worker overrides it with: python -m app.jobs.worker
# --proxy-headers makes the client address come from X-Forwarded-For, but only from the
# addresses in FORWARDED_ALLOW_IPS (uvicorn reads that variable; default is 127.0.0.1).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
