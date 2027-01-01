# fastapi-starter

## Vision

A production-grade Python FastAPI starter template. It is the Python sibling to
`hono-starter` and `fastify-starter`: same modular structure, response envelope,
and operational defaults, written as idiomatic FastAPI. Unlike those two it
includes a database, because most Python APIs need one and wiring up async
sessions, migrations, and database tests is the slow part of starting.

## Goals

- Idiomatic async FastAPI on Python 3.14, managed by uv.
- Modular structure: `modules/<name>/{models,schemas,service,dependencies,router}`.
- PostgreSQL through async SQLAlchemy 2.1, with Alembic migrations.
- Tests run against real PostgreSQL with no manual setup beyond Docker.
- Strict typing throughout (mypy strict).
- Structured stdout-only logging with a request ID on every line of a request.
- Full middleware stack: request ID, secure headers, CORS, rate limiting,
  compression, timeout, body limit.
- Fail-fast settings validation that never prints secret values.
- Hardened Docker image, GitHub Actions CI with a Docker smoke test, Dependabot,
  Git hooks, `.editorconfig`.
- Preserve the `{ success, data?, error?, message?, count?, details? }` envelope.

## Non-Goals

- No authentication. The right choice depends on the project (sessions, JWT, or
  a hosted provider).
- No background jobs, cache, or Redis.
- No frontend, monorepo, or generated client. Operation IDs are kept clean so a
  client can be generated from the OpenAPI document.
- No deployment configuration for a specific host.
- No databases other than PostgreSQL.

## Architecture

A `create_app()` factory builds the FastAPI instance, adds middleware and error
handlers, and mounts the module routers under `/api`. Each app owns its own
settings and database engine, so tests can build apps with different settings.

### Key Components

- **`src/app/main.py`**: app assembly and lifespan (closes the connection pool on
  shutdown). Operation IDs are the route function names. Docs are off in production.
- **`src/app/models.py`**: imports every model module so Alembic sees all tables.
- **`src/app/core/config.py`**: settings. `postgres://` and `postgresql://` URLs
  are rewritten for psycopg 3, since hosts hand out either form.
- **`src/app/core/database.py`**: engine, session dependency, and the model base
  class (constraint naming convention, timezone-aware datetimes).
- **`src/app/core/errors.py`**: `AppError`, `NotFoundError`, `ConflictError`, and
  the handlers that turn every error into the envelope.
- **`src/app/core/responses.py`**: typed envelope models, so the envelope also
  appears in the OpenAPI document.
- **`src/app/core/middleware.py`**: pure ASGI middleware.
- **`src/app/modules/health/`**: `/health` and `/ready`.
- **`src/app/modules/example/`**: reference CRUD module, meant to be copied and
  then deleted.

### Data Flow

Router (HTTP, commits) → dependencies (load the record or 404) → service
(queries and rules, flushes) → PostgreSQL. Services never commit, so a request
that calls several services stays one transaction.

### Middleware Order

```
request ID + request log → secure headers → CORS → rate limit
  → gzip → timeout + unexpected errors → body limit → routes
```

The request ID, headers, and CORS come first so every response, including 429
and 500, carries them and is readable by allowed origins. Rate limiting runs
before any body is read. The body limit runs inside the timeout, so slow uploads
are bounded.

### Routes

- `GET /`: API info
- `GET /health`, `GET /ready`: probes, not rate-limited
- `GET /docs`, `GET /redoc`, `GET /openapi.json`: non-production only
- `GET|POST /api/example`, `GET|PATCH|DELETE /api/example/{example_id}`

### Error Handling

- Validation → 422 with `details` (location, message, type). The submitted value
  is left out, so passwords are not echoed back.
- `AppError` subclasses and `HTTPException` → their status.
- Saving a row that another request just deleted → 409.
- Values the database rejects → 400. Database unreachable or pool exhausted → 503.
- Timeout → 503. Oversized body → 413.
- Anything else → 500; message hidden in production, always logged. If the
  response has already started, the connection is closed instead.

## Key Decisions

| Decision         | Choice                                        | Rationale                                                                       |
| ---------------- | --------------------------------------------- | ------------------------------------------------------------------------------- |
| Package manager  | uv                                            | One fast tool for Python versions, dependencies, and the lockfile               |
| Layout           | Package per domain, `src/app`                 | Scales better than folders per file type; matches sibling templates             |
| Package name     | Always `app`                                  | New projects need no import changes                                             |
| Database         | PostgreSQL + async SQLAlchemy 2.1             | Mature and fully typed; async avoids a thread per request                       |
| Models           | SQLAlchemy + Pydantic, not SQLModel           | Keeps the database shape separate from the public API                           |
| Driver           | psycopg 3                                     | One driver for both the async app and migrations                                |
| IDs              | UUIDv7                                        | Not guessable like integers; time-ordered, so indexes stay compact              |
| Transactions     | Routes commit, services flush                 | Services compose inside one transaction                                         |
| Uniqueness       | Enforced by the constraint                    | Checking first leaves a race between two requests                               |
| Validation error | 422, not the siblings' 400                    | FastAPI's default, which its OpenAPI output and tooling expect                  |
| Middleware       | Pure ASGI                                     | `BaseHTTPMiddleware` adds overhead and breaks context variables                 |
| Body limit       | FastAPI's `max_body_size` on the `/api` router | App-wide, its 413 skips the middleware and loses CORS headers and the request ID |
| Rate limit       | Small in-memory middleware                    | No dependency; replace with a shared store when scaling out                     |
| Proxy trust      | Uvicorn's `FORWARDED_ALLOW_IPS`               | Built in; trusts only named proxies                                             |
| Health           | `/health` and `/ready` are separate           | A database outage should not restart healthy containers                         |
| Migrations       | Separate one-shot step                        | Running them at app startup races between replicas                              |
| Logging          | structlog, stdout only                        | Structured context; 12-factor                                                   |
| Type checker     | mypy strict                                   | Has a Pydantic plugin; newer checkers do not yet match it                       |
| Tests            | Real PostgreSQL through Testcontainers        | SQLite behaves differently and hides bugs                                       |
| Task runner      | just                                          | uv has no script runner                                                         |
| Git hooks        | prek                                          | Runs pre-commit configuration, installed by uv                                  |

## Edge Cases & Constraints

- A model not imported in `src/app/models.py` is invisible to Alembic. If its
  table already exists, autogenerate proposes dropping it.
- Sessions close before the response is sent, so streaming responses must open
  their own.
- Blocking calls inside `async def` routes stall the whole process.
- Lazy loading relationships fails under async; load them explicitly with
  `selectinload` or `joinedload`.
- A timeout cannot stop a plain `def` handler, which runs in a thread.
- Rate limit counters are per process, and IPv6 clients are keyed per full address.
- The body limit covers `/api` only. Routes added elsewhere need their own.
- FastAPI has native OpenTelemetry support. Exporting needs the
  `fastapi[opentelemetry]` extra, which is not installed.
- PostgreSQL is published on 5433 locally to avoid clashing with an existing one.

## Open Questions

- None.

## References

- Sibling templates: `../hono-starter`, `../fastify-starter`
- [FastAPI documentation](https://fastapi.tiangolo.com)
- [full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template)
- [fastapi-best-practices](https://github.com/zhanymkanov/fastapi-best-practices)
- [uv Docker guide](https://docs.astral.sh/uv/guides/integration/docker/)
