#!/usr/bin/env bash
# Local PostgreSQL 18 helper for VeritasLayer dev/test.
# No Docker: initializes a cluster under .pgdata and listens on 127.0.0.1:55432.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PGDATA="${VERITAS_PGDATA:-$ROOT/.pgdata}"
PGHOST="${VERITAS_PGHOST:-127.0.0.1}"
PGPORT="${VERITAS_PGPORT:-55432}"
PGUSER="${VERITAS_PGUSER:-$(whoami)}"
DEV_DB="${VERITAS_DB:-veritas_dev}"
TEST_DB="${VERITAS_TEST_DB:-veritas_test}"
LOG="$PGDATA/postgres.log"

pg_ctl_cmd() { pg_ctl -D "$PGDATA" "$@"; }

is_running() { pg_ctl_cmd status >/dev/null 2>&1; }

init_cluster() {
  if [ -f "$PGDATA/PG_VERSION" ]; then
    return 0
  fi
  mkdir -p "$PGDATA"
  chmod 700 "$PGDATA"
  initdb -D "$PGDATA" -U "$PGUSER" --auth=trust --encoding=UTF8 --locale=C.UTF-8 >/dev/null
  cat >> "$PGDATA/postgresql.conf" <<EOF

# VeritasLayer local dev settings
listen_addresses = '$PGHOST'
port = $PGPORT
unix_socket_directories = '$PGDATA'
fsync = on
synchronous_commit = on
max_connections = 100
shared_buffers = 256MB
EOF
}

ensure_db() {
  local db="$1"
  if ! psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d postgres -tAc \
      "SELECT 1 FROM pg_database WHERE datname='$db'" | grep -q 1; then
    createdb -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$db"
  fi
}

start() {
  init_cluster
  if ! is_running; then
    pg_ctl_cmd -l "$LOG" -o "-p $PGPORT -h $PGHOST -k $PGDATA" start >/dev/null
  fi
  for _ in $(seq 1 30); do
    if pg_isready -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" >/dev/null 2>&1; then
      ensure_db "$DEV_DB"
      ensure_db "$TEST_DB"
      echo "postgres ready: postgresql://$PGUSER@$PGHOST:$PGPORT/$DEV_DB"
      return 0
    fi
    sleep 0.5
  done
  echo "postgres did not become ready; see $LOG" >&2
  tail -20 "$LOG" >&2 || true
  return 1
}

stop() {
  if is_running; then
    pg_ctl_cmd stop -m fast >/dev/null
    echo "postgres stopped"
  else
    echo "postgres not running"
  fi
}

status() {
  if is_running; then
    pg_isready -h "$PGHOST" -p "$PGPORT" -U "$PGUSER"
  else
    echo "postgres not running ($PGDATA)"
    return 1
  fi
}

recreate_db() {
  local db="$1"
  start >/dev/null
  dropdb -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" --if-exists --force "$db"
  createdb -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$db"
  echo "recreated database $db"
}

case "${1:-}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  reset-test) recreate_db "$TEST_DB" ;;
  reset-dev) recreate_db "$DEV_DB" ;;
  psql) shift; exec psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$DEV_DB" "$@" ;;
  *) echo "usage: $0 {start|stop|status|reset-test|reset-dev|psql}" >&2; exit 2 ;;
esac
