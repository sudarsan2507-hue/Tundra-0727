#!/usr/bin/env bash
# Nightly PostgreSQL backup (add to cron: 15 3 * * * /opt/hostlink/HOSTLINK/infrastructure/deployment/backup.sh)
set -euo pipefail
cd "$(dirname "$0")/.."
DEST=${BACKUP_DIR:-/var/backups/hostlink}; mkdir -p "$DEST"
docker compose -f docker-compose.yml --env-file .env exec -T db pg_dump -U hostlink hostlink | gzip > "$DEST/hostlink-$(date +%F).sql.gz"
find "$DEST" -name 'hostlink-*.sql.gz' -mtime +14 -delete
