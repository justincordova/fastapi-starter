# syntax=docker/dockerfile:1

# A named stage lets Dependabot update the uv version
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# --- Build: install locked dependencies, then the app ---
FROM python:3.14-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_NO_DEV=1

COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --frozen --no-install-project

COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
  uv sync --locked --no-editable

# --- Runtime ---
FROM python:3.14-slim AS runtime
RUN useradd --system --uid 1001 app
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1

# Files stay root-owned (read-only to the app); the process runs as the unprivileged `app` user
COPY --from=build /app/.venv ./.venv
COPY alembic.ini ./
COPY migrations ./migrations

USER app
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", 8000)}/health', timeout=3)"]

# `exec` makes uvicorn PID 1, so it receives SIGTERM. It gets 8s to finish open requests, which is
# below Docker's 10s kill timeout.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --no-server-header --timeout-graceful-shutdown 8"]
