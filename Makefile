.PHONY: deps-up deps-down ci backend frontend api-types

deps-up:
	docker compose -f infra/compose/docker-compose.dev.yml up -d --wait

deps-down:
	docker compose -f infra/compose/docker-compose.dev.yml down

ci:
	scripts/ci.sh all

backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && pnpm dev:ops
