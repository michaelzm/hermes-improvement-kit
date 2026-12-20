"""Hermes cron (--no-agent): tell the owner once when a thermostat has been unreachable for >10 min, and once when it is back."""
import json, time, urllib.request
from datetime import datetime
from pathlib import Path

# Adapt to your thermostats: entity id -> room name used in the message.
ENT = {"climate.heizung_bad": "Bad", "climate.heizung_wohnzimmer": "Wohnzimmer", "climate.heizung_buro": "Büro"}
STATE = Path("/opt/data/workspace/.heating-watch.json")
env = dict(l.split("=", 1) for l in Path("/opt/data/.env").read_text().splitlines() if "=" in l and not l.startswith("#"))
url, tok = env.get("HASS_URL", "http://host.docker.internal:8123").rstrip("/"), env["HASS_TOKEN"].strip()
seen = json.loads(STATE.read_text()) if STATE.exists() else {}
down, back = [], []
for e, name in ENT.items():
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{url}/api/states/{e}", headers={"Authorization": f"Bearer {tok}"}), timeout=15) as r:
            s = json.load(r)
    except Exception:
        raise SystemExit(0)                     # HA itself unreachable: not this watcher's job
    since = datetime.fromisoformat(s["last_changed"]).timestamp()
    if s["state"] == "unavailable" and time.time() - since > 600:
        if not seen.get(e):
            seen[e] = since; down.append((name, datetime.fromtimestamp(since).strftime("%H:%M")))
    elif s["state"] != "unavailable" and seen.get(e):
        seen.pop(e); back.append(name)
STATE.write_text(json.dumps(seen))
if down:
    print("⚠️ Heizung nicht erreichbar: " + ", ".join(f"{n} (seit {t})" for n, t in down)
          + ". Zeitpläne greifen so lange nicht. Meist ist es die Thread-Verbindung (Apple TV muss an sein); "
            "der Server versucht es automatisch weiter.")
if back:
    print("✅ Heizung wieder erreichbar: " + ", ".join(back) + ". Der aktuelle Zeitplan-Zustand wurde automatisch neu gesetzt.")
