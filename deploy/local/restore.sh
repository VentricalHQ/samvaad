#!/usr/bin/env bash
# Restores a backup made by backup.sh: the database (psql < dump; the dump drops and recreates the tables) and the app's /data volume (untar over it).
#   deploy/local/restore.sh <ts> [--dry-run]       <ts> is the timestamp in the file names, e.g. 20261127-0250
#   deploy/local/restore.sh --list                 show the backups
# It asks you to type the namespace name before it overwrites anything. To rehearse, point it at a scratch namespace:
#   NS=scratch PG_POD=postgres-0 APP=pod/some-pod deploy/local/restore.sh <ts>
set -euo pipefail
NS="${NS:-voice-agent}"
PG_POD="${PG_POD:-postgres-0}"
APP="${APP:-deploy/voice-agent}"
PG_USER="${PG_USER:-voice_agent}"
PG_DB="${PG_DB:-voice_agent}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/voice-agent-backups}"

if [ "${1:-}" = "--list" ]; then
  ls -lh "$BACKUP_DIR"/pg-*.sql.gz "$BACKUP_DIR"/data-*.tgz 2>/dev/null | awk '{print $5, $NF}'
  exit 0
fi
TS="${1:-}"
[ -n "$TS" ] || { echo "usage: restore.sh <ts> [--dry-run] | --list" >&2; exit 2; }
DRY=""
[ "${2:-}" = "--dry-run" ] && DRY=1
PG_FILE="$BACKUP_DIR/pg-$TS.sql.gz"
DATA_FILE="$BACKUP_DIR/data-$TS.tgz"
[ -f "$PG_FILE" ] || { echo "no such backup: $PG_FILE" >&2; exit 1; }
[ -f "$DATA_FILE" ] || { echo "no such backup: $DATA_FILE" >&2; exit 1; }
gzip -t "$PG_FILE"
tar tzf "$DATA_FILE" > /dev/null

echo "restore plan"
echo "  database : $(ls -lh "$PG_FILE" | awk '{print $5}')  $PG_FILE  ->  $NS/$PG_POD ($PG_DB)"
echo "  /data    : $(ls -lh "$DATA_FILE" | awk '{print $5}')  $DATA_FILE  ->  $NS/$APP:/data"
echo "  tables in the dump: $(gzip -dc "$PG_FILE" | grep -c '^CREATE TABLE')"
if [ -n "$DRY" ]; then
  echo "dry run: nothing was changed"
  exit 0
fi
echo
echo "This OVERWRITES the database and the files in /data of namespace '$NS'."
printf "Type the namespace name (%s) to continue: " "$NS"
read -r answer
[ "$answer" = "$NS" ] || { echo "not confirmed, nothing changed"; exit 1; }

gzip -dc "$PG_FILE" | kubectl -n "$NS" exec -i "$PG_POD" -- psql -U "$PG_USER" -d "$PG_DB" -v ON_ERROR_STOP=1 -q -o /dev/null
kubectl -n "$NS" exec -i "$APP" -- tar xzf - -C /data < "$DATA_FILE"
echo "restored $TS"
