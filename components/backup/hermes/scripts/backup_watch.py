"""Hermes cron watchdog (--no-agent): prints a German alert only when the nightly backup failed or is stale; silent otherwise.
Reads the status file that $HOME/backup/backup.sh writes (/opt/data = ~/.hermes inside the Hermes container)."""
import json, time
from pathlib import Path
p = Path("/opt/data/workspace/backup-status.json")
if not p.exists():
    print("⚠️ Backup: Es gibt noch keinen Backup-Status. Lief das nächtliche Backup schon einmal? (~/backup/backup.sh)")
    raise SystemExit
try:
    s = json.loads(p.read_text())
except Exception:
    print("⚠️ Backup: Statusdatei ist unlesbar."); raise SystemExit
age_h = (time.time() - s.get("epoch", 0)) / 3600
if not s.get("ok"):
    hint = ""
    d = (s.get("detail") or "").lower()
    if any(k in d for k in ("icloud", "401", "421", "unauthorized", "trust", "authent", "pcs", "2fa")):
        hint = "\nVermutlich ist die iCloud-Anmeldung abgelaufen: auf dem Server `sh ~/backup/icloud-login.sh` ausführen."
    print(f"⚠️ Backup fehlgeschlagen ({s.get('time')}, Schritt: {s.get('step')}).{hint}\nDetails: ~/backup/last-run.log")
elif age_h > 36:
    print(f"⚠️ Backup: letztes erfolgreiches Backup ist {age_h:.0f} Stunden alt ({s.get('time')}). Läuft der Timer? `systemctl --user status hermes-backup.timer`")
