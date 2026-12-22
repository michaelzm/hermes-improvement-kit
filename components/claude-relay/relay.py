"""Claude relay: the owner steers a Claude Code session on the server from Signal.

  /claudean     start a session (working dir WORKDIR, same memory/notes as the owner's terminal sessions)
  <anything>    goes to Claude Code; the answer comes back on Signal (photos/files are saved and passed as paths)
  /claudestopp  abort the current run (the session stays open)
  /claudeaus    end the session
  /c <text>     goes to the Claude session that is already open in a terminal on this machine (see listen.py), if one
                listens; so does a reply that quotes one of its messages ("🤖 Claude ..."). The Hermes agent stays available meanwhile.
It reads the owner's messages directly from the signal-cli event stream (sender authenticated by Signal) and answers
through signal-cli itself - the Hermes agent is not involved and cannot inject anything: messages from other numbers,
including the agent's own, are ignored. Claude Code runs in permission mode "auto" with prompts answered by nobody,
so anything that would need an interactive OK is refused. The session ends by itself after IDLE_HOURS.
GET /status (read-only, no secrets) tells the Hermes plugin whether to keep its hands off.
"""
import base64, json, logging, os, queue, signal, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIGNAL_URL = os.environ.get("SIGNAL_URL", "http://127.0.0.1:8096").rstrip("/")
OWNER = os.environ["OWNER_SIGNAL"]
WORKDIR = os.environ.get("WORKDIR", os.path.expanduser("~"))
CLAUDE = os.environ.get("CLAUDE_BIN", os.path.expanduser("~/.local/bin/claude"))
IDLE_H = float(os.environ.get("IDLE_HOURS", "3"))
RUN_TIMEOUT = int(os.environ.get("RUN_TIMEOUT_MIN", "45")) * 60
HERE = os.path.dirname(os.path.abspath(__file__))
STATE, INBOX = os.path.join(HERE, "state.json"), os.path.join(HERE, "inbox")
TERMINAL, ALIVE = os.path.join(HERE, "terminal.jsonl"), os.path.join(HERE, "terminal.alive")   # inbox and heartbeat of listen.py
CHUNK = 1800
ON = {"/claudean", "claudean", "/claude an", "claude an"}
OFF = {"/claudeaus", "claudeaus", "/claude aus", "claude aus"}
STOP = {"/claudestopp", "claudestopp", "/claudestop", "/claude stopp"}
OWNER_NAME = os.environ.get("OWNER_NAME", "<OWNER_NAME>")
ASSISTANT_NAME = os.environ.get("ASSISTANT_NAME", "<ASSISTANT_NAME>")
SYSTEM = (f"Du wirst gerade über Signal gesteuert: {OWNER_NAME} schreibt dir vom Handy, deine Antwort geht als Signal-Nachricht "
          "zurück. Antworte auf Deutsch, knapp und als reiner Text: kein Markdown (keine **, #, Tabellen, Codeblöcke nur wenn "
          "nötig und kurz). Es gibt keine Rückfrage-Dialoge: wenn du eine Entscheidung brauchst, stell die Frage am Ende deiner "
          "Antwort als Text und warte auf seine nächste Nachricht. Für sudo braucht er sein eigenes Terminal; gib ihm dann einen "
          "kurzen Befehl. Anhänge, die er schickt, liegen als Dateipfad in der Nachricht.")
log = logging.getLogger("claude-relay")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
_lock = threading.RLock()
_q: "queue.Queue[str]" = queue.Queue()
_proc: subprocess.Popen | None = None


def load() -> dict:
    try:
        return json.load(open(STATE))
    except (OSError, ValueError):
        return {"active": False}


def save(s: dict) -> None:
    tmp = STATE + ".tmp"; json.dump(s, open(tmp, "w")); os.replace(tmp, STATE)


def rpc(method: str, params: dict, timeout=60):
    body = json.dumps({"jsonrpc": "2.0", "method": method, "params": params, "id": str(time.time())}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{SIGNAL_URL}/api/v1/rpc", body, {"Content-Type": "application/json"}), timeout=timeout) as r:
            out = json.load(r)
        return out.get("result")
    except Exception as e:  # noqa: BLE001
        log.warning("signal %s failed: %s", method, e)
        return None


def say(text: str) -> None:
    text = text.strip() or "(keine Ausgabe)"
    for i in range(0, len(text), CHUNK):
        rpc("send", {"recipient": [OWNER], "message": text[i:i + CHUNK]})


def typing(stop: threading.Event) -> None:
    while not stop.is_set():
        rpc("sendTyping", {"recipient": [OWNER]}, timeout=10)
        stop.wait(10)


def run_claude(prompt: str) -> str:
    global _proc
    with _lock:
        sid = load().get("session_id")
    cmd = [CLAUDE, "-p", prompt, "--output-format", "json", "--permission-mode", "auto", "--permission-prompts", "none",
           "--append-system-prompt", SYSTEM]
    if sid:
        cmd += ["--resume", sid]
    env = dict(os.environ)
    stop = threading.Event(); threading.Thread(target=typing, args=(stop,), daemon=True).start()
    try:
        _proc = subprocess.Popen(cmd, cwd=WORKDIR, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 start_new_session=True)
        try:
            out, err = _proc.communicate(timeout=RUN_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(_proc.pid, signal.SIGTERM); _proc.communicate()
            return f"⚠️ Nach {RUN_TIMEOUT // 60} Min abgebrochen (zu lang). Die Sitzung bleibt offen, schreib einfach weiter."
        rc = _proc.returncode
    finally:
        _proc = None; stop.set()
    if rc in (-signal.SIGTERM, -signal.SIGKILL, 143):
        return "⏹️ Abgebrochen."
    try:
        d = json.loads(out)
    except ValueError:
        return f"⚠️ Claude Code ist nicht sauber gelaufen (Code {rc}): {(err or out)[-300:]}"
    with _lock:
        s = load()
        if s.get("active") and d.get("session_id"):
            s["session_id"] = d["session_id"]; save(s)
    res = d.get("result") or ""
    if d.get("is_error") and "authenticate" in res.lower():
        return ("⚠️ Claude Code ist nicht angemeldet. Auf dem Server einmal: claude setup-token, dann "
                "sh ~/claude-relay/set-token.sh")
    return res


def worker() -> None:
    while True:
        prompt = _q.get()
        with _lock:
            if not load().get("active"):
                continue
        log.info("run (%d chars)", len(prompt))
        say(run_claude(prompt))


def fetch_attachments(dm: dict) -> list[str]:
    paths = []
    for a in dm.get("attachments") or []:
        r = rpc("getAttachment", {"id": a.get("id")})
        data = r.get("data") if isinstance(r, dict) else r
        if not data:
            continue
        name = (a.get("filename") or a.get("id") or "anhang").replace("/", "_")
        p = os.path.join(INBOX, f"{time.strftime('%Y%m%d-%H%M%S')}-{name}")
        if "." not in os.path.basename(p) and a.get("contentType", "").startswith("image/"):
            p += "." + a["contentType"].split("/")[1].split(";")[0]
        open(p, "wb").write(base64.b64decode(data)); paths.append(p)
    return paths


def terminal_listens() -> bool:
    try:
        return time.time() - os.path.getmtime(ALIVE) < 90
    except OSError:
        return False


def to_terminal(dm: dict, text: str) -> None:
    """Hand the message to the open terminal session: one JSON line in its inbox."""
    if not terminal_listens():
        return say("🤖 Gerade hört keine Claude-Sitzung zu. Deine Nachricht ist gespeichert und wird gelesen, sobald wieder eine läuft."
                   if queue_line(dm, text) else "⚠️ Die Nachricht konnte ich nicht speichern.")
    ok = queue_line(dm, text)
    rpc("sendReaction", {"recipient": [OWNER], "emoji": "👀" if ok else "⚠️", "targetAuthor": OWNER, "targetTimestamp": dm.get("timestamp")}, timeout=10)


def queue_line(dm: dict, text: str) -> bool:
    row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "text": text, "files": fetch_attachments(dm), "quoted": ((dm.get("quote") or {}).get("text") or "")[:300]}
    try:
        with _lock, open(os.open(TERMINAL, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError as e:
        log.warning("terminal inbox: %s", e)
        return False


def handle(dm: dict) -> None:
    text = (dm.get("message") or "").strip()
    low = " ".join(text.lower().split())
    if low not in ON | OFF | STOP and (low.split(" ")[0] in ("/c", "/claude") or
                                       ((dm.get("quote") or {}).get("text") or "").lstrip().startswith("🤖 Claude")):
        first = text.split(None, 1)
        if first and first[0].lower() in ("/c", "/claude"):
            text = first[1] if len(first) > 1 else ""
        return to_terminal(dm, text)
    if (dm.get("quote") or {}).get("text", "").lstrip().startswith("🔐 Freigabe"):
        return                                                   # approvals belong to the Freigabe service
    with _lock:
        s = load()
        if low in ON:
            if s.get("active"):
                return say("🛠️ Die Claude-Sitzung läuft schon. Schreib einfach; /claudeaus beendet sie.")
            save({"active": True, "started": time.time(), "last": time.time(), "session_id": None})
            return say("🛠️ Claude-Sitzung an. Schreib mir, was du willst (wie im Terminal). Antworten können ein paar "
                       "Minuten dauern. /claudestopp bricht den laufenden Schritt ab, /claudeaus beendet die Sitzung. "
                       f"{ASSISTANT_NAME} hört so lange nicht mit.")
        if not s.get("active"):
            return
        if low in OFF:
            if _proc:
                os.killpg(_proc.pid, signal.SIGTERM)
            while not _q.empty():
                _q.get_nowait()
            save({"active": False, "last_session_id": s.get("session_id")})
            return say(f"👋 Claude-Sitzung beendet. {ASSISTANT_NAME} ist wieder da.")
        if low in STOP:
            if _proc:
                os.killpg(_proc.pid, signal.SIGTERM)
            else:
                say("Gerade läuft nichts.")
            return
        s["last"] = time.time(); save(s)
    files = fetch_attachments(dm)
    prompt = text + (f"\n\nAnhänge von {OWNER_NAME}: " + ", ".join(files) if files else "")
    if prompt.strip():
        if _proc or not _q.empty():
            rpc("sendReaction", {"recipient": [OWNER], "emoji": "⏳", "targetAuthor": OWNER,
                                 "targetTimestamp": dm.get("timestamp")}, timeout=10)
        _q.put(prompt)


def listener() -> None:
    while True:
        try:
            with urllib.request.urlopen(f"{SIGNAL_URL}/api/v1/events", timeout=900) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        env = json.loads(line[5:]).get("envelope") or {}
                    except ValueError:
                        continue
                    dm = env.get("dataMessage") or {}
                    if env.get("sourceNumber") != OWNER or not dm or dm.get("reaction") or dm.get("groupInfo"):
                        continue
                    dm.setdefault("timestamp", env.get("timestamp"))
                    try:
                        handle(dm)
                    except Exception as e:  # noqa: BLE001
                        log.warning("handle: %s", e)
        except Exception as e:  # noqa: BLE001
            log.warning("signal listener: %s (reconnecting)", e)
        time.sleep(5)


def idle_watch() -> None:
    while True:
        time.sleep(60)
        with _lock:
            s = load()
            if s.get("active") and not _proc and time.time() - s.get("last", 0) > IDLE_H * 3600:
                save({"active": False, "last_session_id": s.get("session_id")})
                say(f"👋 Claude-Sitzung nach {IDLE_H:g} h ohne Nachricht beendet. {ASSISTANT_NAME} ist wieder da.")


class Status(BaseHTTPRequestHandler):
    def do_GET(self):
        b = json.dumps({"active": bool(load().get("active")), "busy": _proc is not None, "terminal": terminal_listens()}).encode()
        self.send_response(200 if self.path == "/status" else 404); self.send_header("Content-Type", "application/json")
        self.end_headers(); self.wfile.write(b if self.path == "/status" else b"{}")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    os.makedirs(INBOX, exist_ok=True)
    for t in (listener, worker, idle_watch):
        threading.Thread(target=t, daemon=True).start()
    servers = [ThreadingHTTPServer((h, 8099), Status) for h in os.environ.get("STATUS_BIND", "127.0.0.1,172.17.0.1").split(",")]
    for s in servers[1:]:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    log.info("claude relay ready (owner %s***, workdir %s)", OWNER[:6], WORKDIR)
    servers[0].serve_forever()
