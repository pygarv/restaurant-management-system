#!/usr/bin/env bash
# Runs the repository checks locally. Mirrors docs/github-templates/workflows/ci.yml.
# Usage: scripts/ci.sh [backend|agent|frontend|infra|all]   (default: all)
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
export RMS_TEST_DATABASE_URL="${RMS_TEST_DATABASE_URL:-postgresql+asyncpg://rms:rms@localhost:55432/rms_test}"
export RMS_REDIS_URL="${RMS_REDIS_URL:-redis://localhost:56379/0}"
FAILED=()  # stages run in this shell (no subshells) so failures reach the summary

stage() { printf '\n== %s\n' "$1"; }
run() {
  local name="$1"; shift
  stage "$name"
  if "$@"; then echo "PASS $name"; else echo "FAIL $name"; FAILED+=("$name"); fi
}

deps_up() {
  docker compose -f infra/compose/docker-compose.dev.yml up -d --wait >/dev/null
}

backend() {
  [ -f backend/pyproject.toml ] || { echo "skip backend: not present"; return 0; }
  deps_up
  cd "$ROOT/backend"
    run "backend sync" uv sync --frozen
    run "backend ruff" uv run ruff check .
    run "backend format" uv run ruff format --check .
    run "backend mypy" uv run mypy app tests
    run "backend pytest" uv run pytest -q -p no:cacheprovider
  cd "$ROOT"
}

agent() {
  [ -f print-agent/pyproject.toml ] || { echo "skip agent: not present"; return 0; }
  cd "$ROOT/print-agent"
    run "agent sync" uv sync --frozen
    run "agent ruff" uv run ruff check .
    run "agent format" uv run ruff format --check .
    run "agent mypy" uv run mypy src tests
    run "agent pytest" uv run pytest -q -p no:cacheprovider
  cd "$ROOT"
}

frontend() {
  [ -f frontend/package.json ] || { echo "skip frontend: not present"; return 0; }
  cd "$ROOT/frontend"
    run "frontend install" pnpm install --frozen-lockfile
    run "frontend typecheck" pnpm -r typecheck
    run "frontend test" pnpm -r --if-present test
    run "frontend build" pnpm -r build
  cd "$ROOT"
}

infra() {
  if [ -f infra/compose/docker-compose.yml ]; then
    run "infra compose config" docker compose -f infra/compose/docker-compose.yml --env-file infra/compose/.env.example config -q
  else
    echo "skip infra: not present"
  fi
  run "yaml files" uv run -q --no-project --with pyyaml python -c "import yaml; [yaml.safe_load(open(f)) for f in ('docs/github-templates/workflows/ci.yml', 'render.yaml')]"
}

case "${1:-all}" in
  backend) backend ;;
  agent) agent ;;
  frontend) frontend ;;
  infra) infra ;;
  all) backend; agent; frontend; infra ;;
  *) echo "usage: $0 [backend|agent|frontend|infra|all]"; exit 2 ;;
esac

printf '\n== summary\n'
if [ "${#FAILED[@]}" -gt 0 ]; then printf 'FAILED: %s\n' "${FAILED[*]}"; exit 1; fi
echo "all checks passed"
