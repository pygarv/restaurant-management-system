<img src="docs/assets/logo.svg" alt="" width="72" height="72">

# Servo

Servo is a restaurant management system: one standard product for restaurants, deployed separately for each client on AWS.
QR ordering, kitchen display, POS and GST billing, reservations, staff and payroll,
recipe-driven inventory, loyalty, and AI-run WhatsApp outreach.

- Requirements: [docs/requirements.md](docs/requirements.md)
- Architecture: [docs/design/architecture.md](docs/design/architecture.md) (readable page: [architecture.html](docs/design/architecture.html))
- Delivery process: [docs/process/README.md](docs/process/README.md)
- Docs index: [docs/README.md](docs/README.md)

## Repository

| Path | What |
|---|---|
| `backend/` | FastAPI service, Celery worker, migrations, tests |
| `frontend/` | Guest app, operations app, shared packages |
| `print-agent/` | Bridge from the cloud print queue to LAN printers |
| `infra/` | Compose files, Terraform module, per-client config |
| `scripts/` | Local tooling, including `ci.sh` |

## Quick start

```
make deps-up          # Postgres and Redis on ports 55432 and 56379
make ci               # every check, same as CI
```

Run the pieces from their own README files: `backend/README.md`, `frontend/README.md`, `print-agent/README.md`.

Try it with demo data:

```
make deps-up
cd backend && uv sync && uv run alembic upgrade head && uv run python -m app.cli seed-demo
make backend                       # API on :8000
make frontend                      # ops app on :5174, sign in owner@tadkahouse.example / Owner@1234
```

## Going live for a client

[docs/runbooks/deploy-new-client.md](docs/runbooks/deploy-new-client.md). The production stack is `infra/compose/docker-compose.yml`; the AWS module is `infra/terraform/modules/client-deploy`.
