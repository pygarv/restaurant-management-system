# Backend

FastAPI service with a Celery worker, on PostgreSQL and Redis.

## Run locally

```
make deps-up                       # from the repo root: Postgres on 55432, Redis on 56379
cd backend
uv sync
uv run alembic upgrade head
uv run python -m app.cli init-outlet --code TADKA --name "Tadka House" \
    --owner-email owner@example.com --owner-password change-me-please
uv run uvicorn app.main:app --reload --port 8000
```

API docs are served at `/docs`. Settings come from `RMS_*` environment variables, see `app/config.py`.

## Layout

```
app/
  core/       identity, outlets, settings, flags, audit, realtime, hooks
  <module>/   models.py, schemas.py, service.py, router.py per business module
migrations/   Alembic revisions
tests/        pytest, real Postgres, migrated with Alembic
```

## Checks

```
uv run ruff check . && uv run ruff format --check . && uv run mypy app tests && uv run pytest
```

Tests need Postgres. They use `RMS_TEST_DATABASE_URL` and default to the dev compose database.
The test database is dropped and rebuilt from migrations at the start of every run.

## Conventions

- Money is an integer number of paise. Quantities of stock are decimals in base units.
- Every business row carries `outlet_id`. Staff tokens list the outlets a user may use, and the
  `X-Outlet-Id` header picks the active one.
- A request is one transaction. It commits before the response is sent. Realtime events queued
  with `emit` publish after that commit.
- Modules talk through service functions and in-process hooks (`app/core/hooks.py`), never
  through each other's tables.
