"""Hermes cron script (--no-agent): report once when the Qwen4 watchdog restarted (or gave up on) the language model.

Install to ~/.hermes/scripts/qwen4_watch.py (= /opt/data/scripts inside the Hermes container). Empty output = silent.
The watchdog (qwen4-watchdog.sh, host side) writes the event file into Hermes' workspace.
"""
import json
from pathlib import Path
ev, seen = Path("/opt/data/workspace/qwen4-watchdog.json"), Path("/opt/data/workspace/.qwen4-watchdog.reported")
if ev.exists():
    e = json.loads(ev.read_text())
    if str(e.get("epoch")) != (seen.read_text().strip() if seen.exists() else ""):
        seen.write_text(str(e.get("epoch")))
        why = "Grafikspeicher voll (vermutlich ein zu großes Bild)" if e.get("oom") else e.get("why")
        if e.get("action") == "gave_up":
            print(f"⚠️ Das Sprachmodell ist abgestürzt ({e.get('time')}, {why}) und 3 Neustarts in einer Stunde haben nicht "
                  f"gereicht. Bitte auf dem Server nachsehen: docker logs {e.get('container', 'ninfer-qwen4')}")
        else:
            print(f"ℹ️ Das Sprachmodell war abgestürzt ({e.get('time')}, {why}) und wurde automatisch neu gestartet. "
                  "Ich war dadurch ein paar Minuten nicht erreichbar.")
