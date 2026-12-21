"""Nemo's view of the sleep controller (~/sleep on the host, data in /opt/data/sleep).

The host controller writes status.json (why awake, upcoming wakes, model state) and reads requests.json, which this
tool writes: one-off wakes {"wakes": [{"id", "at_ts", "reason"}]} and {"stay_awake": {"until_ts", "reason"}}.
The controller validates everything itself (wakes within 14 days, staying awake at most 12 h).
"""
import json, os, time, uuid
from datetime import datetime, timedelta
from pathlib import Path

D = Path(os.environ.get("HERMES_HOME", "/opt/data")) / "sleep"

SCHEMA = {
    "name": "wachplan",
    "description": (
        "Der Rechner, auf dem du läufst, schläft, wenn nichts zu tun ist, um Strom zu sparen. Er wacht "
        "tagsüber alle paar Minuten, nachts seltener auf, liest neue Signal-Nachrichten und schläft wieder; das "
        "Sprachmodell wird bei Bedarf geladen (~45 s). Deine Cron-Aufgaben und die Zeit-Automationen in Home "
        "Assistant wecken ihn automatisch rechtzeitig: dafür brauchst du dieses Tool NICHT. Wenn du etwas zu einer "
        "Uhrzeit tun willst, leg eine Cron-Aufgabe an. Aktionen: 'anzeigen' (warum wach, nächste Weckzeiten, "
        "Schlaf-Statistik), 'wach_bleiben' (bis zu 12 h, z.B. solange ein langer Hintergrundprozess läuft, den du "
        "danach prüfen musst; mit leerer zeit beendest du es), 'wecken' (einmaliger Weckzeitpunkt ohne Aufgabe, selten "
        "nötig), 'loeschen' (Weckzeitpunkt per id entfernen)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "aktion": {"type": "string", "enum": ["anzeigen", "wach_bleiben", "wecken", "loeschen"]},
            "zeit": {"type": "string",
                     "description": "Uhrzeit 'HH:MM' (nächstes Vorkommen) oder 'YYYY-MM-DD HH:MM' (Ortszeit); "
                                    "bei 'wach_bleiben' leer = beenden"},
            "grund": {"type": "string", "description": "kurz, wofür"},
            "id": {"type": "string", "description": "für 'loeschen'"},
        },
        "required": ["aktion"],
    },
}


def _when(s: str) -> float:
    s = s.strip().replace("T", " ")
    now = datetime.now()
    if len(s) <= 5:
        h, m = map(int, s.split(":"))
        t = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if t <= now:
            t += timedelta(days=1)
        return t.timestamp()
    return datetime.fromisoformat(s).timestamp()


def _load() -> dict:
    try:
        return json.loads((D / "requests.json").read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save(d: dict) -> None:
    D.mkdir(exist_ok=True)
    tmp = D / "requests.json.tmp"
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1))
    os.replace(tmp, D / "requests.json")


def _fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %d.%m. %H:%M")


def wachplan(args: dict, **_) -> str:
    try:
        a = args.get("aktion")
        now = time.time()
        req = _load()
        req["wakes"] = [w for w in req.get("wakes", []) if float(w.get("at_ts", 0)) > now - 600]
        if a == "anzeigen":
            try:
                st = json.loads((D / "status.json").read_text())
            except Exception:  # noqa: BLE001
                return json.dumps({"fehler": "Schlaf-Steuerung meldet keinen Status (läuft ~/sleep auf dem Host?)"})
            stay = req.get("stay_awake") or {}
            return json.dumps({
                "automatisch_schlafen": st.get("enabled"),
                "wach_weil": st.get("busy") or ["nichts zu tun - schläft gleich"],
                "naechste_weckzeiten": st.get("upcoming"),
                "einstellungen": st.get("settings"),
                "modell": st.get("model", {}).get("state"),
                "letzte_24h": st.get("last_24h"),
                "deine_weckzeiten": [{"id": w["id"], "zeit": _fmt(w["at_ts"]), "grund": w.get("reason")} for w in req["wakes"]],
                "wach_bleiben_bis": _fmt(stay["until_ts"]) if float(stay.get("until_ts", 0)) > now else None,
            }, ensure_ascii=False)
        if a == "wach_bleiben":
            if not args.get("zeit"):
                req.pop("stay_awake", None)
                _save(req)
                return json.dumps({"ok": True, "info": "wach_bleiben beendet"})
            until = _when(args["zeit"])
            if until - now > 12 * 3600:
                return json.dumps({"fehler": "höchstens 12 Stunden"})
            req["stay_awake"] = {"until_ts": until, "reason": (args.get("grund") or "")[:80]}
            _save(req)
            return json.dumps({"ok": True, "wach_bis": _fmt(until)}, ensure_ascii=False)
        if a == "wecken":
            at = _when(args.get("zeit") or "")
            if not now < at < now + 14 * 86400:
                return json.dumps({"fehler": "Zeit muss in den nächsten 14 Tagen liegen"})
            if len(req["wakes"]) >= 50:
                return json.dumps({"fehler": "zu viele Weckzeiten"})
            w = {"id": uuid.uuid4().hex[:6], "at_ts": at, "reason": (args.get("grund") or "")[:80]}
            req["wakes"].append(w)
            _save(req)
            return json.dumps({"ok": True, "id": w["id"], "zeit": _fmt(at),
                               "hinweis": "Weckt nur den Rechner. Soll dann etwas passieren, brauchst du eine Cron-Aufgabe."},
                              ensure_ascii=False)
        if a == "loeschen":
            before = len(req["wakes"])
            req["wakes"] = [w for w in req["wakes"] if w.get("id") != args.get("id")]
            _save(req)
            return json.dumps({"ok": len(req["wakes"]) < before})
        return json.dumps({"fehler": f"unbekannte aktion {a}"})
    except Exception as e:  # noqa: BLE001
        return json.dumps({"fehler": str(e)})


def register(ctx) -> None:
    ctx.register_tool(name="wachplan", toolset="schlaf", schema=SCHEMA, handler=wachplan, emoji="😴",
                      description=SCHEMA["description"])
