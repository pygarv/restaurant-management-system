#!/usr/bin/env bash
# Restore a database dump into the running stack. Usage: restore.sh /path/to/db.dump
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: $0 db.dump" >&2; exit 2; }
cd "$(dirname "$0")/../compose"
read -r -p "This replaces the live database. Type 'restore' to continue: " ok
[ "$ok" = "restore" ] || exit 1
docker compose stop api worker beat web
docker compose exec -T postgres dropdb -U rms --if-exists rms
docker compose exec -T postgres createdb -U rms rms
docker compose exec -T postgres pg_restore -U rms -d rms --no-owner < "$1"
docker compose up -d
