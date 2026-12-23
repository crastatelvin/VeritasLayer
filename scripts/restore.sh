#!/usr/bin/env bash
# Restore a backup into a target database and replay destroyed-key audit records.
#
#   scripts/restore.sh <BACKUP_DIR> <TARGET_DATABASE_URL>
#
# The target database must exist and be empty. Restore is a deliberate,
# two-person operation: stop the API and worker first (docs/RUNBOOK.md).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP="${1:?usage: restore.sh <BACKUP_DIR> <TARGET_DATABASE_URL>}"
TARGET="${2:?usage: restore.sh <BACKUP_DIR> <TARGET_DATABASE_URL>}"

if [ ! -f "$BACKUP/database.dump" ]; then
  echo "no database.dump in $BACKUP" >&2
  exit 2
fi
if command -v sha256sum >/dev/null; then
  (cd "$BACKUP" && sha256sum -c database.dump.sha256)
fi

echo "[restore] database -> $TARGET"
pg_restore --no-owner --no-privileges --no-comments --dbname "$TARGET" "$BACKUP/database.dump"

DATA_DIR="${VERITAS_DATA_DIR:-$ROOT/.data}"
if [ -d "$BACKUP/objects" ]; then
  echo "[restore] objects -> $DATA_DIR/objects"
  mkdir -p "$DATA_DIR/objects"
  rsync -a "$BACKUP/objects/" "$DATA_DIR/objects/"
fi
if [ -d "$BACKUP/keys" ]; then
  echo "[restore] keys -> $DATA_DIR/keys"
  mkdir -p "$DATA_DIR/keys"
  rsync -a "$BACKUP/keys/" "$DATA_DIR/keys/"
fi

echo "[restore] replaying key destructions recorded after the backup"
VERITAS_DATABASE_URL="$TARGET" "$ROOT/.venv/bin/python" "$ROOT/scripts/restore_replay.py"
echo "[restore] done; start the API only after the drill in docs/RUNBOOK.md passes"
