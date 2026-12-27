#!/usr/bin/env bash
# Starts the demo: migrate, seed once, then run the API, the worker and Caddy.
# If any of the three exits, the container exits and Render restarts it.
set -euo pipefail
cd /app

# Render gives postgres:// URLs; SQLAlchemy needs the asyncpg driver named.
if [ -n "${DATABASE_URL:-}" ]; then
  export RMS_DATABASE_URL="postgresql+asyncpg://${DATABASE_URL#*://}"
fi

# Render's generated secrets are not always valid Fernet keys. Derive a stable one from the
# generated value when needed, so phone numbers stay readable across restarts.
RMS_ENCRYPTION_KEY="$(python - <<'PY'
import base64, hashlib, os
from cryptography.fernet import Fernet
key = os.environ["RMS_ENCRYPTION_KEY"]
try:
    Fernet(key.encode())
except ValueError:
    key = base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()).decode()
print(key)
PY
)"
export RMS_ENCRYPTION_KEY

# Everything is served from one address: Render's own (RENDER_EXTERNAL_URL), or DEMO_BASE_URL
# for a custom domain. Set here so links and media follow whatever address the service has.
BASE_URL="${DEMO_BASE_URL:-${RENDER_EXTERNAL_URL:-http://localhost:${PORT:-10000}}}"
export RMS_PUBLIC_BASE_URL="$BASE_URL/guest"
export RMS_MEDIA_BASE_URL="$BASE_URL/media"
export RMS_CORS_ORIGINS="[\"$BASE_URL\"]"

alembic upgrade head
python -m app.cli seed-demo --if-empty \
  --owner-password "${DEMO_OWNER_PASSWORD:?set DEMO_OWNER_PASSWORD}" \
  --staff-password "${DEMO_STAFF_PASSWORD:?set DEMO_STAFF_PASSWORD}"

uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers &
celery -A app.worker.celery worker -B --pool solo --loglevel INFO \
  --schedule /tmp/celerybeat-schedule &
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile &

wait -n
echo "a process exited; stopping the container" >&2
exit 1
