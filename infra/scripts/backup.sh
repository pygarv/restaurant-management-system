#!/usr/bin/env bash
# Nightly backup: database dump and media, uploaded to S3 when BACKUP_BUCKET is set.
# Run from cron on the host: 0 2 * * * /opt/rms/infra/scripts/backup.sh
set -euo pipefail
cd "$(dirname "$0")/../compose"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="${BACKUP_DIR:-/var/backups/rms}"
mkdir -p "$OUT"

docker compose exec -T postgres pg_dump -U rms -Fc rms > "$OUT/db-$STAMP.dump"
docker compose exec -T api tar -C /data -cf - media > "$OUT/media-$STAMP.tar"

if [ -n "${BACKUP_BUCKET:-}" ]; then
  aws s3 cp "$OUT/db-$STAMP.dump" "s3://$BACKUP_BUCKET/db/"
  aws s3 cp "$OUT/media-$STAMP.tar" "s3://$BACKUP_BUCKET/media/"
fi
# Keep two weeks locally.
find "$OUT" -type f -mtime +14 -delete
echo "backup $STAMP done"
