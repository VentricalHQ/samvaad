#!/usr/bin/env bash
# Backs up the local kind cluster's data to ~/voice-agent-backups (override with BACKUP_DIR):
#   pg-<ts>.sql.gz   pg_dump --clean --if-exists of the corpus database (via kubectl exec; no password is read or printed)
#   data-<ts>.tgz    the app's /data volume
# Files are chmod 600; the newest 48 of each kind are kept. Prints sizes and the row count of every table.
#   deploy/local/backup.sh              back up now
#   deploy/local/backup.sh --install    install a launchd job that runs it hourly (macOS)
#   deploy/local/backup.sh --uninstall  remove that job
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NS="${NS:-voice-agent}"
PG_POD="${PG_POD:-postgres-0}"
APP="${APP:-deploy/voice-agent}"
PG_USER="${PG_USER:-voice_agent}"
PG_DB="${PG_DB:-voice_agent}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/voice-agent-backups}"
KEEP=48
LABEL=in.solarsquare.voice-agent-backup
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

case "${1:-}" in
  --install)
    mkdir -p "$HOME/Library/LaunchAgents" "$BACKUP_DIR"
    sed -e "s|__SCRIPT__|$HERE/backup.sh|g" -e "s|__LOG__|$BACKUP_DIR/backup.log|g" -e "s|__PATH__|$PATH|g" "$HERE/$LABEL.plist" > "$PLIST"
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "installed: runs every hour, log $BACKUP_DIR/backup.log"
    exit 0 ;;
  --uninstall)
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    echo "uninstalled"
    exit 0 ;;
  "") ;;
  *) echo "usage: backup.sh [--install|--uninstall]" >&2; exit 2 ;;
esac

umask 077
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
TS="$(date +%Y%m%d-%H%M)"
PG_FILE="$BACKUP_DIR/pg-$TS.sql.gz"
DATA_FILE="$BACKUP_DIR/data-$TS.tgz"

# write to a temp name and rename, so a failed run never leaves a truncated file that looks like a backup
kubectl -n "$NS" exec "$PG_POD" -- pg_dump -U "$PG_USER" -d "$PG_DB" --clean --if-exists | gzip > "$PG_FILE.tmp"
gzip -t "$PG_FILE.tmp"
mv "$PG_FILE.tmp" "$PG_FILE"
kubectl -n "$NS" exec "$APP" -- tar czf - -C /data . > "$DATA_FILE.tmp"
tar tzf "$DATA_FILE.tmp" > /dev/null
mv "$DATA_FILE.tmp" "$DATA_FILE"
chmod 600 "$PG_FILE" "$DATA_FILE"

# keep the newest $KEEP of each kind
for pattern in 'pg-*.sql.gz' 'data-*.tgz'; do
  ls -1t "$BACKUP_DIR"/$pattern 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do rm -f "$old"; done
done

echo "backup $TS"
ls -l "$PG_FILE" "$DATA_FILE" | awk '{printf "  %-60s %s bytes\n", $NF, $5}'
echo "table row counts:"
kubectl -n "$NS" exec "$PG_POD" -- psql -U "$PG_USER" -d "$PG_DB" -At -F ' ' -c \
  "SELECT table_name, (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text FROM information_schema.tables WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY 1" \
  | awk '{printf "  %-24s %s\n", $1, $2}'
