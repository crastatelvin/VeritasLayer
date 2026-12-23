#!/usr/bin/env bash
# Backup VeritasLayer: Postgres (custom format), payload objects and local keys.
#
#   scripts/backup.sh [DEST_DIR]
#
# Defaults: DEST_DIR=backups/<UTC timestamp>, database from VERITAS_DATABASE_URL,
# data from VERITAS_DATA_DIR. In production the object store is S3 (versioned +
# Object Lock) and the KEK lives in KMS, so only the database dump and a manifest
# belong in this backup directory - see docs/RUNBOOK.md.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATABASE_URL="${VERITAS_DATABASE_URL:-postgresql://$(whoami)@127.0.0.1:55432/veritas_dev}"
DATA_DIR="${VERITAS_DATA_DIR:-$ROOT/.data}"
DEST="${1:-$ROOT/backups/$(date -u +%Y%m%dT%H%M%SZ)}"

mkdir -p "$DEST"
echo "[backup] database -> $DEST/database.dump"
pg_dump --format=custom --no-owner --no-privileges --file "$DEST/database.dump" "$DATABASE_URL"

if [ -d "$DATA_DIR/objects" ]; then
  echo "[backup] objects -> $DEST/objects"
  mkdir -p "$DEST/objects"
  rsync -a "$DATA_DIR/objects/" "$DEST/objects/"
fi
if [ -d "$DATA_DIR/keys" ]; then
  echo "[backup] keys -> $DEST/keys (dev/CE only; production uses KMS)"
  mkdir -p "$DEST/keys"
  rsync -a "$DATA_DIR/keys/" "$DEST/keys/"
fi

{
  echo "created_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "database_url=${DATABASE_URL%%@*}@…"
  echo "ledger_events=$(psql "$DATABASE_URL" -tAc 'SELECT count(*) FROM ledger_events')"
  echo "decisions=$(psql "$DATABASE_URL" -tAc 'SELECT count(*) FROM decisions')"
  echo "destroyed_keys=$(psql "$DATABASE_URL" -tAc "SELECT count(*) FROM encryption_keys WHERE status = 'destroyed'")"
  echo "key_destroyed_audit=$(psql "$DATABASE_URL" -tAc 'SELECT count(*) FROM key_destroyed_audit')"
} > "$DEST/manifest.txt"
sha256sum "$DEST/database.dump" > "$DEST/database.dump.sha256"
echo "[backup] done: $DEST"
