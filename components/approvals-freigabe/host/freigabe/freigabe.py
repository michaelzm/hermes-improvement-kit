"""Freigabe: one approval service for everything the assistant (Hermes) may only do with the owner's OK.

  * Capabilities (capabilities.json, host-only - the agent cannot read or change it) say what can be requested,
    by whom (caller token), and what the service itself does once approved ("effect").
  * A request becomes one card on Signal. Only the owner's 👍 / 👎 on that card - or a quoted reply - counts; this
    service reads it directly from the signal-cli event stream (sender authenticated by Signal, never by the agent).
  * Effects run here, with credentials the agent does not have:
      browser_unlock - Chromium managed policy without the capability's patterns for window_minutes
      mail_send      - tells the mail service (internal token) to send / discard the draft
  * The agent can only: list capabilities, request, read status, report done/cancel (which also re-locks).
"""
import hmac, json, logging, os, re, secrets, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALLERS = {os.environ["IRIS_TOKEN"]: "iris", os.environ["MAIL_CALLER_TOKEN"]: "mail"}
MAIL_URL = os.environ.get("MAIL_URL", "http://172.17.0.1:8093").rstrip("/")
MAIL_INTERNAL = os.environ["MAIL_INTERNAL_TOKEN"]
SIGNAL_URL = os.environ.get("SIGNAL_URL", "http://172.17.0.1:8096").rstrip("/")
OWNER = os.environ["OWNER_SIGNAL"]
CAPS = json.load(open("/app/capabilities.json"))
POLICY, LOCKED = "/policies/hermes-guard.json", json.load(open("/app/browser-policy-locked.json"))
DATA = "/data/requests.json"
CARD_MAX = 1800
log = logging.getLogger("freigabe")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
_lock = threading.RLock()


def load() -> dict:
    try:
        return json.load(open(DATA))
    except (OSError, ValueError):
        return {}


def save(d: dict) -> None:
    tmp = DATA + ".tmp"; json.dump(d, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, DATA)


# ------------------------------------------------------------------ effects
def apply_browser_policy(d: dict) -> None:
    """Locked policy minus the patterns of every currently approved browser_unlock request."""
    drop = [re.compile(p) for r in d.values() if r["status"] == "approved"
            for p in CAPS.get(r["capability"], {}).get("effect", {}).get("patterns", [])
            if CAPS[r["capability"]]["effect"]["type"] == "browser_unlock"]
    pol = json.loads(json.dumps(LOCKED))
    pol["URLBlocklist"] = [u for u in pol["URLBlocklist"] if not any(x.search(u) for x in drop)]
    try:
        current = json.load(open(POLICY))
    except (OSError, ValueError):
        current = None
    if current != pol:
        tmp = POLICY + ".tmp"; json.dump(pol, open(tmp, "w"), indent=2); os.replace(tmp, POLICY)
        log.info("browser policy now: %s", "unlocked " + str(len(LOCKED["URLBlocklist"]) - len(pol["URLBlocklist"])) + " entries" if drop else "locked")


def mail_decide(ref: str, action: str) -> str:
    req = urllib.request.Request(f"{MAIL_URL}/internal/decide", json.dumps({"id": ref, "action": action}).encode(),
                                 {"Authorization": f"Bearer {MAIL_INTERNAL}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            return json.load(r).get("message", "")
    except Exception as e:  # noqa: BLE001
        return f"⚠️ Mail-Dienst nicht erreichbar: {type(e).__name__}"


# ------------------------------------------------------------------ signal
def sig(method: str, params: dict) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": secrets.token_hex(4)}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{SIGNAL_URL}/api/v1/rpc", body, {"Content-Type": "application/json"}), timeout=30) as r:
            out = json.load(r)
        if "error" in out:
            log.warning("signal %s: %s", method, str(out["error"])[:200])
        return {"ok": "error" not in out, "result": out.get("result") or {}}
    except Exception as e:  # noqa: BLE001
        log.warning("signal %s failed: %s", method, e)
        return {"ok": False}


def say(text: str, edit_ts=None):
    p = {"recipient": [OWNER], "message": text}
    if edit_ts:
        p["editTimestamp"] = int(edit_ts)
    r = sig("send", p)
    return r["result"].get("timestamp") if r.get("ok") else None


_owner_uuid = ""


def is_owner(env: dict) -> bool:
    global _owner_uuid
    if env.get("sourceNumber") == OWNER:
        return True
    if not _owner_uuid:
        r = sig("getUserStatus", {"recipient": [OWNER]})
        for x in (r.get("result") or []) if r.get("ok") else []:
            _owner_uuid = x.get("uuid") or ""
    return bool(_owner_uuid) and env.get("sourceUuid") == _owner_uuid


YES = {"👍", "✅", "👍🏻", "👍🏼", "👍🏽", "👍🏾", "👍🏿"}
NO = {"👎", "❌", "👎🏻", "👎🏼", "👎🏽", "👎🏾", "👎🏿"}
WORDS = {"ja": "yes", "ok": "yes", "erlauben": "yes", "senden": "yes", "bestellen": "yes",
         "nein": "no", "ablehnen": "no", "verwerfen": "no", "abbrechen": "no"}
HOWTO = "👍 = erlauben · 👎 = ablehnen (lange auf diese Nachricht drücken und reagieren)"


def card(r: dict, body: str | None = None) -> str:
    cap = CAPS[r["capability"]]
    head = f"🔐 Freigabe (#{r['id']}): {cap['title']}"
    if r.get("reason"):
        head += f"\nWarum: {r['reason']}"
    text = body if body is not None else r["details"]
    return head + "\n\n" + (text if len(text) <= CARD_MAX else text[:CARD_MAX] + " …") + "\n\nℹ️ " + cap["explain"]


def decide(rid: str, choice: str) -> None:
    with _lock:
        d = load(); r = d.get(rid)
        if not r or r["status"] != "pending":
            return
        cap = CAPS[r["capability"]]
        if time.time() > r["expires"]:
            r["status"] = "expired"; save(d); return
        r["status"] = "approved" if choice == "yes" else "denied"; r["decided_at"] = time.time()
        if choice == "yes" and cap.get("window_minutes"):
            r["window_until"] = time.time() + cap["window_minutes"] * 60
        save(d)
        etype = cap["effect"]["type"]
    stamp = time.strftime("%H:%M")
    log.info("request %s (%s): owner chose %s", rid, r["capability"], choice)
    if etype == "browser_unlock":
        with _lock:
            apply_browser_policy(load())
        note = (f"🔓 Erlaubt ({stamp}) – {cap['window_minutes']} Min, <ASSISTANT_NAME> macht jetzt weiter." if choice == "yes"
                else f"❌ Abgelehnt ({stamp}).")
    elif etype == "mail_send":
        note = mail_decide(r["ref"], "send" if choice == "yes" else "cancel") or ("✅" if choice == "yes" else "❌")
        with _lock:
            d = load(); d[rid]["status"] = "done" if choice == "yes" and note.startswith("✅") else ("failed" if choice == "yes" else "denied")
            d[rid]["result"] = note; save(d)
    else:
        note = "?"
    say(card(r, r.get("short") or r["details"]) + f"\n\n{note}", r.get("card"))


def listener() -> None:
    while True:
        try:
            with urllib.request.urlopen(f"{SIGNAL_URL}/api/v1/events", timeout=600) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        env = json.loads(line[5:]).get("envelope") or {}
                    except ValueError:
                        continue
                    dm = env.get("dataMessage") or {}
                    if not dm or not is_owner(env):
                        continue
                    choice, ts = None, None
                    rx = dm.get("reaction")
                    if rx and not rx.get("isRemove"):
                        choice = "yes" if rx.get("emoji") in YES else "no" if rx.get("emoji") in NO else None
                        ts = rx.get("targetSentTimestamp")
                    elif dm.get("quote") and dm.get("message"):
                        choice = WORDS.get(dm["message"].strip().strip(".!").lower()); ts = dm["quote"].get("id")
                    if choice and ts:
                        with _lock:
                            rid = next((k for k, r in load().items() if r.get("card") == int(ts) and r["status"] == "pending"), None)
                        if rid:
                            threading.Thread(target=decide, args=(rid, choice), daemon=True).start()
        except Exception as e:  # noqa: BLE001
            log.warning("signal listener: %s (reconnecting)", e)
        time.sleep(5)


def janitor() -> None:
    while True:
        with _lock:
            d, changed = load(), False
            for r in d.values():
                if r["status"] == "approved" and r.get("window_until") and time.time() > r["window_until"]:
                    r["status"] = "timeout"; changed = True
                    say(card(r, r.get("short") or r["details"]) + "\n\n🔒 Zeit abgelaufen, wieder gesperrt.", r.get("card"))
                elif r["status"] == "pending" and time.time() > r["expires"]:
                    r["status"] = "expired"; changed = True
                    if CAPS[r["capability"]]["effect"]["type"] == "mail_send":
                        mail_decide(r["ref"], "cancel")
                    say(card(r, r.get("short") or r["details"]) + "\n\n⌛ Ohne Antwort abgelaufen, nichts passiert.", r.get("card"))
            if changed:
                save(d)
            apply_browser_policy(d)
        time.sleep(15)


def public(r: dict) -> dict:
    out = {k: r.get(k) for k in ("id", "capability", "status", "result")}
    if r["status"] == "approved" and r.get("window_until"):
        out["minutes_left"] = max(0, round((r["window_until"] - time.time()) / 60, 1))
    return out


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def _caller(self):
        tok = self.headers.get("Authorization", "").removeprefix("Bearer ")
        for t, name in CALLERS.items():
            if hmac.compare_digest(tok, t):
                return name
        self._send(401, {"error": "unauthorized"}); return None

    def log_message(self, *a):
        pass

    def do_GET(self):
        who = self._caller()
        if not who:
            return
        if self.path == "/capabilities":
            return self._send(200, {k: {"title": c["title"], "explain": c["explain"], "window_minutes": c.get("window_minutes")}
                                    for k, c in CAPS.items() if who in c["callers"]})
        m = re.fullmatch(r"/requests/([0-9a-f]{8})", self.path)
        r = load().get(m.group(1)) if m else None
        return self._send(200, public(r)) if r and r["caller"] == who else self._send(404, {"error": "not found"})

    def do_POST(self):
        who = self._caller()
        if not who:
            return
        try:
            p = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if self.path == "/requests":
            cap_id = str(p.get("capability", ""))
            cap = CAPS.get(cap_id)
            if not cap or who not in cap["callers"]:
                return self._send(403, {"error": f"Fähigkeit '{cap_id}' gibt es nicht (für dich). Verfügbar: GET /capabilities"})
            details = str(p.get("details", "")).strip()
            if not details:
                return self._send(400, {"error": "details fehlt: genau beschreiben, was passieren soll"})
            with _lock:
                d = load()
                if cap.get("one_at_a_time") and any(r["capability"] == cap_id and r["status"] in ("pending", "approved") for r in d.values()):
                    return self._send(409, {"error": "Es gibt schon eine offene Freigabe dafür; erst abschließen (done/cancel) oder ablaufen lassen."})
                if sum(r["status"] == "pending" for r in d.values()) >= 15:
                    return self._send(429, {"error": "zu viele offene Freigaben"})
                r = {"id": secrets.token_hex(4), "capability": cap_id, "caller": who, "status": "pending", "created": time.time(),
                     "expires": time.time() + cap.get("request_ttl_minutes", 120) * 60, "details": details[:30000],
                     "short": str(p.get("short", ""))[:CARD_MAX] or None, "reason": str(p.get("reason", ""))[:300], "ref": str(p.get("ref", ""))[:40]}
                d[r["id"]] = r; save(d)
            # long details go first as plain messages; the card (the one to react to) comes last
            if len(details) > CARD_MAX:
                for i in range(0, len(details), CARD_MAX):
                    say(details[i:i + CARD_MAX])
                ts = say(card(r, (r["short"] or "Details siehe Nachrichten oben.")) + "\n\n" + HOWTO)
            else:
                ts = say(card(r) + "\n\n" + HOWTO)
            with _lock:
                d = load(); d[r["id"]]["card"] = ts
                if not ts:
                    d[r["id"]]["status"] = "failed"
                save(d)
                return self._send(200 if ts else 502, public(d[r["id"]]))
        m = re.fullmatch(r"/requests/([0-9a-f]{8})/(done|cancel)", self.path)
        if m:
            with _lock:
                d = load(); r = d.get(m.group(1))
                if not r or r["caller"] != who:
                    return self._send(404, {"error": "not found"})
                if r["status"] in ("pending", "approved"):
                    ok = m.group(2) == "done" and r["status"] == "approved"
                    r["status"] = "done" if ok else "cancelled"
                    r["result"] = str(p.get("result", ""))[:300]
                    save(d); apply_browser_policy(d)
                    note = (f"✅ Erledigt ({time.strftime('%H:%M')})" if ok else f"🔒 Abgebrochen ({time.strftime('%H:%M')})") \
                        + (f": {r['result']}" if r["result"] else "") + (" · wieder gesperrt" if CAPS[r["capability"]].get("window_minutes") else "")
                    say(card(r, r.get("short") or r["details"]) + "\n\n" + note, r.get("card"))
                return self._send(200, public(r))
        return self._send(404, {"error": "not found"})


if __name__ == "__main__":
    with _lock:
        d = load()
        for r in d.values():
            if r["status"] == "approved":
                r["status"] = "timeout"          # fail-safe: a restart never keeps anything unlocked
        if d:
            save(d)
        apply_browser_policy(d)
    threading.Thread(target=listener, daemon=True).start()
    threading.Thread(target=janitor, daemon=True).start()
    log.info("freigabe on :8098 - capabilities: %s", ", ".join(CAPS))
    ThreadingHTTPServer(("0.0.0.0", 8098), H).serve_forever()
