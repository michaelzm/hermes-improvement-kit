#!/bin/bash
# Nightly encrypted backup of the Hermes setup's own data to iCloud Drive (restic over rclone). Run by the systemd user
# timer hermes-backup.timer; status goes to ~/.hermes/workspace/backup-status.json, which a Hermes cron watchdog reads.
# Models, caches and live databases are excluded (excludes.txt); databases go in as consistent dumps instead.
set -uo pipefail
B="$HOME/backup"; STATUS="$HOME/.hermes/workspace/backup-status.json"; LOG="$B/last-run.log"
BACKUP_HOST="${BACKUP_HOST:-$(hostname -s)}"   # restic --host tag; keep it stable across reinstalls
mkdir -p "$(dirname "$STATUS")" "$B/dumps" "$B/cache"; exec > >(tee "$LOG") 2>&1
step=start
status() { python3 - "$STATUS" "$1" "$step" "${2:-}" <<'PY'
import json, sys, time
path, ok, step, extra = sys.argv[1:5]
d = {"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "epoch": int(time.time()), "ok": ok == "ok", "step": step}
if extra: d["detail"] = extra[-600:]
json.dump(d, open(path, "w"), ensure_ascii=False)
PY
}
fail() { echo "FAILED at $step"; status fail "$(tail -5 "$LOG" | tr '\n' ' ')"; exit 1; }
restic() { docker run --rm -i --env-file "$B/secrets.env" -e RESTIC_CACHE_DIR=/cache -v "$B/rclone:/config/rclone" \
  -v "$B/cache:/cache" -v "$HOME:/src:ro" --hostname "$BACKUP_HOST" hermes-backup restic "$@"; }
exists() { docker inspect "$1" >/dev/null 2>&1; }   # a component that is installed must succeed; absent ones are skipped

if exists paperless; then
  step=paperless-export
  docker exec -u paperless paperless document_exporter /usr/src/paperless/export -d -c --no-progress-bar || fail
fi
if exists hindsight-db; then
  step=hindsight-dump
  docker exec hindsight-db pg_dump -U hindsight -Fc hindsight > "$B/dumps/hindsight.dump.tmp" \
    && mv "$B/dumps/hindsight.dump.tmp" "$B/dumps/hindsight.dump" || fail
fi
if [ -f "$HOME/.hermes/state.db" ]; then
  step=hermes-db-snapshot   # SQLite online backup API: consistent copy while Hermes keeps running
  python3 - "$HOME/.hermes/state.db" "$B/dumps/hermes-state.db" <<'PY' || fail
import sqlite3, sys
s = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True); d = sqlite3.connect(sys.argv[2]); s.backup(d); d.close()
PY
fi
step=repo-init
restic cat config >/dev/null 2>&1 || restic init || fail

step=backup
# Folders relative to $HOME (one per kit component) + Hermes data + user systemd units + Claude Code memory notes.
CANDIDATES=(paperless/export paperless/compose.yaml paperless/secrets.env .hermes hermes mail tts recall hindsight
            homeassistant browser freigabe claude-relay signal backup archivki ninfer-all searxng desktop
            HyperQwen/local .config/systemd/user ".claude/projects/$(echo "$HOME" | tr / -)/memory")
PATHS=()
for p in "${CANDIDATES[@]}"; do [ -e "$HOME/$p" ] && PATHS+=("/src/$p"); done
for f in "$HOME"/HyperQwen/qwen4/*.yml "$HOME"/HyperQwen/qwen4/*.yaml "$HOME"/HyperQwen/qwen4/.env; do
  [ -f "$f" ] && PATHS+=("/src${f#"$HOME"}"); done
restic backup --host "$BACKUP_HOST" --tag nightly --exclude-file /src/backup/excludes.txt "${PATHS[@]}" || fail
step=forget
restic forget --host "$BACKUP_HOST" --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune || fail
if [ "$(date +%d)" = 01 ]; then step=check; restic check --read-data-subset=10% || fail; fi
step=done
SNAP=$(restic snapshots --latest 1 --json | python3 -c 'import json,sys; s=json.load(sys.stdin)[-1]; print(s["short_id"], s.get("summary",{}).get("total_bytes_processed",""))')
status ok "snapshot $SNAP"
echo "OK $SNAP"
