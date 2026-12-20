"""mail: the assistant's own mailbox (IMAP/SMTP, e.g. GMX) for Hermes, behind a small local HTTP API.

The mailbox password lives only here (~/mail on the host), never in the Hermes container. The agent can read and
search mail, but it can only *request* a send: every draft becomes a request at the Freigabe service (~/freigabe),
which shows the owner the whole email on Signal; only their 👍 there makes Freigabe call POST /internal/decide here
with a token that exists only on the host (MAIL_INTERNAL_TOKEN), never in Hermes.

A background loop also tells the owner on Signal when new mail arrives (without marking it read).

API for Hermes ("Authorization: Bearer $MAIL_TOKEN"):
  GET  /health
  GET  /folders
  GET  /list?folder=inbox&limit=20&unseen=0
  GET  /read?folder=inbox&uid=123
  GET  /search?q=...&folder=inbox&limit=20
  POST /drafts      {"to": [...], "cc": [...], "subject": "...", "body": "...", "reply_to_uid": 123, "folder": "inbox"}
  GET  /drafts/<id>
For Freigabe only ("Authorization: Bearer $MAIL_INTERNAL_TOKEN"):
  POST /internal/decide {"id": "...", "action": "send"|"cancel"}
"""
from __future__ import annotations

import base64
import email
import email.policy
import email.utils
import hmac
import html.parser
import imaplib
import json
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
import urllib.parse
import urllib.request
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("mail")

ADDR = os.environ["MAIL_ADDRESS"]
PASSWORD = os.environ["MAIL_PASSWORD"]
FROM_NAME = os.environ.get("MAIL_FROM_NAME", "")
IMAP_HOST = os.environ.get("IMAP_HOST", "imap.gmx.net")
IMAP_PORT = int(os.environ.get("IMAP_PORT", "993"))
SMTP_HOST = os.environ.get("SMTP_HOST", "mail.gmx.net")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
TOKEN = os.environ["MAIL_TOKEN"]
SIGNAL_URL = os.environ.get("SIGNAL_URL", "http://172.17.0.1:8096").rstrip("/")
SIGNAL_ACCOUNT = os.environ["SIGNAL_ACCOUNT"]   # the assistant's own Signal number (sender of cards/notices)
FREIGABE_URL = os.environ.get("FREIGABE_URL", "http://172.17.0.1:8098").rstrip("/")
FREIGABE_TOKEN = os.environ["FREIGABE_TOKEN"]          # this service -> Freigabe (host-only)
INTERNAL_TOKEN = os.environ["MAIL_INTERNAL_TOKEN"]     # Freigabe -> this service (host-only, never in Hermes)
OWNER = os.environ["OWNER_SIGNAL"]               # the user's Signal number: the only one who can approve
NOTIFY_EVERY = int(os.environ.get("MAIL_NOTIFY_SECONDS", "120"))
NOTIFY_IGNORE = [s.strip().lower() for s in os.environ.get("MAIL_NOTIFY_IGNORE", "").split(",") if s.strip()]
DATA = os.environ.get("MAIL_DATA", "/data")
PORT = int(os.environ.get("PORT", "8093"))
DRAFT_TTL = 24 * 3600
MAX_BODY = 20000
MAX_ATTACHMENT = 25_000_000  # bytes
CTX = ssl.create_default_context()
_lock = threading.Lock()          # guards drafts.json / state.json


# ---------------------------------------------------------------- helpers
def _load(name: str, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(name: str, obj) -> None:
    path = os.path.join(DATA, name)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def mutf7_decode(s: str) -> str:
    def dec(m):
        b = m.group(1)
        if not b:
            return "&"
        b = b.replace(",", "/")
        return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be")
    return re.sub(r"&([A-Za-z0-9+,]*)-", dec, s)


def mutf7_encode(s: str) -> str:
    out, buf = [], ""
    def flush():
        nonlocal buf
        if buf:
            out.append("&" + base64.b64encode(buf.encode("utf-16-be")).decode().rstrip("=").replace("/", ",") + "-")
            buf = ""
    for ch in s:
        if 0x20 <= ord(ch) <= 0x7e:
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf += ch
    flush()
    return "".join(out)


ALIASES = {"inbox": "INBOX", "posteingang": "INBOX", "sent": "Gesendet", "gesendet": "Gesendet",
           "drafts": "Entwürfe", "entwürfe": "Entwürfe", "spam": "Spamverdacht", "spamverdacht": "Spamverdacht",
           "trash": "Gelöscht", "gelöscht": "Gelöscht"}


def folder_name(f: str | None) -> str:
    f = (f or "inbox").strip()
    return mutf7_encode(ALIASES.get(f.lower(), f))


def imap() -> imaplib.IMAP4_SSL:
    m = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT, ssl_context=CTX, timeout=30)
    m.login(ADDR, PASSWORD)
    return m


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts, self.skip = [], 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        elif tag in ("br", "p", "div", "tr", "li", "h1", "h2", "h3", "table"):
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith("http"):
                self.parts.append(f" [{href[:200]}] ")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self.skip:
            self.skip -= 1
    def handle_data(self, d):
        if not self.skip:
            self.parts.append(d)


def html_to_text(h: str) -> str:
    p = _Text()
    try:
        p.feed(h)
    except Exception:  # noqa: BLE001
        pass
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\xa0]+", " ", "".join(p.parts))).strip()


def _addr_list(v) -> str:
    return ", ".join(f"{n} <{a}>" if n else a for n, a in email.utils.getaddresses([str(v)])) if v else ""


def summary(uid: str, raw_header: bytes, flags: str) -> dict:
    msg = email.message_from_bytes(raw_header, policy=email.policy.default)
    return {"uid": int(uid), "date": str(msg.get("Date", "")), "from": _addr_list(msg.get("From")),
            "to": _addr_list(msg.get("To")), "subject": str(msg.get("Subject", "")),
            "seen": "\\Seen" in flags}


def fetch_summaries(m, uids: list[bytes]) -> list[dict]:
    if not uids:
        return []
    typ, data = m.uid("FETCH", b",".join(uids).decode(),
                      "(UID FLAGS BODY.PEEK[HEADER.FIELDS (DATE FROM TO SUBJECT)])")
    out = []
    for item in data:
        if isinstance(item, tuple):
            meta = item[0].decode(errors="replace")
            uid = re.search(r"UID (\d+)", meta)
            flags = re.search(r"FLAGS \(([^)]*)\)", meta)
            if uid:
                out.append(summary(uid.group(1), item[1], flags.group(1) if flags else ""))
    out.sort(key=lambda d: d["uid"], reverse=True)
    return out


def body_text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except Exception:  # noqa: BLE001
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = html_to_text(text)
    return text.strip()


# ---------------------------------------------------------------- signal (via the local signal-cli HTTP daemon)
def sig(method: str, params: dict) -> dict:
    req = urllib.request.Request(f"{SIGNAL_URL}/api/v1/rpc", headers={"Content-Type": "application/json"},
                                 data=json.dumps({"jsonrpc": "2.0", "method": method, "params": params,
                                                  "id": secrets.token_hex(4)}).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.load(r)
        if "error" in out:
            log.warning("signal %s failed: %s", method, str(out["error"])[:200])
            return {"ok": False}
        return {"ok": True, "result": out.get("result") or {}}
    except Exception as e:  # noqa: BLE001
        log.warning("signal %s failed: %s %s", method, type(e).__name__, str(e)[:150])
        return {"ok": False}


def say(text: str, edit_ts: int | None = None) -> int | None:
    """Send a message to the owner (or edit an earlier one); returns its Signal timestamp."""
    params = {"recipient": [OWNER], "message": text}
    if edit_ts:
        params["editTimestamp"] = int(edit_ts)
    r = sig("send", params)
    return r["result"].get("timestamp") if r.get("ok") else None


def chunks(text: str, size: int) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)] or [""]


# ---------------------------------------------------------------- drafts
def _valid_addr(a: str) -> bool:
    return bool(re.fullmatch(r"[^@\s<>,;]+@[^@\s<>,;]+\.[A-Za-z]{2,}", a))


def _norm_addrs(v) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        v = re.split(r"[,;]", v)
    out = []
    for item in v:
        for _n, a in email.utils.getaddresses([str(item)]):
            a = a.strip()
            if a:
                if not _valid_addr(a):
                    raise ValueError(f"ungültige Adresse: {a}")
                out.append(a)
    return out


def card_text(d: dict) -> str:
    head = [f"✉️ E-Mail zur Freigabe (#{d['id']})", f"An: {', '.join(d['to'])}"]
    if d["cc"]:
        head.append(f"Cc: {', '.join(d['cc'])}")
    head.append(f"Betreff: {d['subject']}")
    if d.get("in_reply_to_subject"):
        head.append(f"Antwort auf: {d['in_reply_to_subject']}")
    return "\n".join(head)


def create_draft(p: dict) -> dict:
    to, cc = _norm_addrs(p.get("to")), _norm_addrs(p.get("cc"))
    subject, body = str(p.get("subject") or "").strip(), str(p.get("body") or "").rstrip()
    if not to:
        raise ValueError("kein Empfänger (to)")
    if not body:
        raise ValueError("leerer Text (body)")
    if len(body) > 30000:
        raise ValueError("Text zu lang (max. 30000 Zeichen)")
    d = {"id": secrets.token_hex(4), "code": secrets.token_hex(8), "status": "pending", "created": time.time(),
         "to": to, "cc": cc, "subject": subject, "body": body, "attempts": 0, "messages": []}
    if p.get("reply_to_uid"):
        m = imap()
        try:
            m.select(folder_name(p.get("folder")), readonly=True)
            typ, data = m.uid("FETCH", str(int(p["reply_to_uid"])),
                              "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID REFERENCES SUBJECT)])")
            raw = next((x[1] for x in data if isinstance(x, tuple)), None)
        finally:
            m.logout()
        if raw is None:
            raise ValueError("Original-Mail (reply_to_uid) nicht gefunden")
        orig = email.message_from_bytes(raw, policy=email.policy.default)
        mid = str(orig.get("Message-ID", "")).strip()
        if mid:
            d["in_reply_to"] = mid
            d["references"] = (str(orig.get("References", "")).strip() + " " + mid).strip()
        d["in_reply_to_subject"] = str(orig.get("Subject", ""))
        if not subject:
            s = d["in_reply_to_subject"]
            d["subject"] = s if s.lower().startswith(("re:", "aw:")) else f"Re: {s}"
    if not d["subject"]:
        raise ValueError("kein Betreff (subject)")
    with _lock:
        drafts = _load("drafts.json", {})
        if sum(1 for x in drafts.values() if x["status"] == "pending") >= 10:
            raise ValueError("zu viele offene Entwürfe (max. 10): erst freigeben oder verwerfen")
        drafts[d["id"]] = d
        _save("drafts.json", drafts)
    head = card_text(d)
    short = head + "\n\n" + (d["body"] if len(d["body"]) <= 1500 else d["body"][:1500] + " …")
    fr = freigabe_request({"capability": "mail_senden", "ref": d["id"], "details": head + "\n\n" + d["body"], "short": short})
    with _lock:
        drafts = _load("drafts.json", {})
        if not fr.get("id"):
            drafts[d["id"]]["status"] = "failed"
            drafts[d["id"]]["error"] = "Freigabe-Anfrage fehlgeschlagen: " + str(fr.get("error", ""))[:150]
        else:
            drafts[d["id"]]["freigabe"] = fr["id"]
        _save("drafts.json", drafts)
        return public(drafts[d["id"]])


def freigabe_request(body: dict) -> dict:
    req = urllib.request.Request(f"{FREIGABE_URL}/requests", json.dumps(body).encode(),
                                 {"Authorization": f"Bearer {FREIGABE_TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except Exception:  # noqa: BLE001
            return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": type(e).__name__}


def public(d: dict) -> dict:
    return {k: d.get(k) for k in ("id", "status", "to", "cc", "subject", "created", "sent_at", "error")}


def send_now(d: dict) -> None:
    msg = EmailMessage()
    msg["From"] = email.utils.formataddr((FROM_NAME, ADDR)) if FROM_NAME else ADDR
    msg["To"] = ", ".join(d["to"])
    if d["cc"]:
        msg["Cc"] = ", ".join(d["cc"])
    msg["Subject"] = d["subject"]
    msg["Date"] = email.utils.formatdate(localtime=True)
    msg["Message-ID"] = email.utils.make_msgid(domain=ADDR.split("@", 1)[1])
    if d.get("in_reply_to"):
        msg["In-Reply-To"] = d["in_reply_to"]
        msg["References"] = d["references"]
    msg.set_content(d["body"])
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as s:
        s.starttls(context=CTX)
        s.login(ADDR, PASSWORD)
        s.send_message(msg)
    try:
        m = imap()
        try:
            m.append(folder_name("sent"), "\\Seen", imaplib.Time2Internaldate(time.time()), msg.as_bytes())
        finally:
            m.logout()
    except Exception as e:  # noqa: BLE001 - sent anyway; only the copy in "Gesendet" is missing
        log.warning("copy to Gesendet failed: %s", type(e).__name__)


def _decide(did: str, action: str) -> dict:
    with _lock:
        drafts = _load("drafts.json", {})
        d = drafts.get(did)
        if d is None or d["status"] != "pending":
            return {"ok": False, "message": "Entwurf ist nicht mehr offen."}
        if time.time() - d["created"] > DRAFT_TTL:
            d["status"] = "expired"
            _save("drafts.json", drafts)
            return {"ok": False, "message": "Entwurf ist abgelaufen (älter als 24 h)."}
        d["status"] = "sending" if action == "send" else "cancelled"
        _save("drafts.json", drafts)
    stamp = time.strftime("%H:%M")
    if action == "cancel":
        return {"ok": True, "message": f"❌ Verworfen ({stamp}), nicht gesendet."}
    try:
        send_now(d)
        status, note = "sent", f"✅ Gesendet ({stamp})"
    except Exception as e:  # noqa: BLE001
        status, note = "failed", f"⚠️ Senden fehlgeschlagen: {type(e).__name__}: {str(e)[:150]}"
        d["error"] = note
    with _lock:
        drafts = _load("drafts.json", {})
        drafts[did]["status"] = status
        drafts[did]["sent_at"] = time.time() if status == "sent" else None
        if status == "failed":
            drafts[did]["error"] = note
        _save("drafts.json", drafts)
    return {"ok": status == "sent", "message": note}


# ---------------------------------------------------------------- new-mail notifier
def notifier() -> None:
    while True:
        try:
            m = imap()
            try:
                typ, data = m.select("INBOX", readonly=True)
                typ, uv = m.response("UIDVALIDITY")
                validity = (uv[0] or b"").decode() if uv and uv[0] else ""
                typ, data = m.uid("SEARCH", None, "ALL")
                uids = [int(x) for x in (data[0] or b"").split()]
                with _lock:
                    st = _load("state.json", {})
                first = st.get("uidvalidity") != validity
                last = 0 if first else st.get("last_uid", 0)
                new = [u for u in uids if u > last]
                if new and not first:
                    for s in fetch_summaries(m, [str(u).encode() for u in new[-10:]]):
                        if s["seen"] or any(x in s["from"].lower() for x in NOTIFY_IGNORE):
                            continue
                        say(f"📬 Neue E-Mail\nVon: {s['from']}\nBetreff: {s['subject']}")
                with _lock:
                    st = _load("state.json", {})
                    st.update(uidvalidity=validity, last_uid=max(uids + [last]))
                    _save("state.json", st)
            finally:
                m.logout()
        except Exception as e:  # noqa: BLE001
            log.warning("notifier: %s %s", type(e).__name__, str(e)[:150])
        time.sleep(NOTIFY_EVERY)


# ---------------------------------------------------------------- http
class Handler(BaseHTTPRequestHandler):
    server_version = "mail/1"

    def log_message(self, fmt, *args):  # keep query strings (search terms) out of the log
        log.info("%s %s %s", self.command, self.path.split("?", 1)[0], args[1] if len(args) > 1 else "")

    def _send(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self) -> bool:
        got = self.headers.get("Authorization", "")
        if hmac.compare_digest(got, f"Bearer {TOKEN}"):
            return True
        self._send(401, {"error": "unauthorized"})
        return False

    def _json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 200_000:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        if not self._auth():
            return
        u = urllib.parse.urlparse(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(u.query).items()}
        try:
            if u.path == "/health":
                return self._send(200, {"ok": True, "address": ADDR})
            if u.path == "/folders":
                m = imap()
                try:
                    typ, boxes = m.list()
                finally:
                    m.logout()
                names = [mutf7_decode(b.decode().rsplit(' "/" ', 1)[-1].strip('"')) for b in boxes]
                return self._send(200, {"folders": names})
            if u.path in ("/list", "/search"):
                limit = max(1, min(int(q.get("limit", 20)), 50))
                m = imap()
                try:
                    typ, _ = m.select(folder_name(q.get("folder")), readonly=True)
                    if typ != "OK":
                        return self._send(404, {"error": "Ordner nicht gefunden"})
                    if u.path == "/search":
                        term = q.get("q", "").strip()
                        if not term:
                            return self._send(400, {"error": "q fehlt"})
                        m.literal = term.encode("utf-8")
                        typ, data = m.uid("SEARCH", "CHARSET", "UTF-8", "TEXT")
                    elif q.get("unseen") in ("1", "true"):
                        typ, data = m.uid("SEARCH", None, "UNSEEN")
                    else:
                        typ, data = m.uid("SEARCH", None, "ALL")
                    uids = (data[0] or b"").split()[-limit:]
                    return self._send(200, {"messages": fetch_summaries(m, uids)})
                finally:
                    m.logout()
            if u.path in ("/read", "/attachment"):
                uid = int(q["uid"])
                m = imap()
                try:
                    typ, _ = m.select(folder_name(q.get("folder")), readonly=True)
                    typ, data = m.uid("FETCH", str(uid), "(FLAGS BODY.PEEK[])")
                finally:
                    m.logout()
                raw = next((x[1] for x in data if isinstance(x, tuple)), None)
                if raw is None:
                    return self._send(404, {"error": "Mail nicht gefunden"})
                msg = email.message_from_bytes(raw, policy=email.policy.default)
                parts = list(msg.iter_attachments())
                if u.path == "/attachment":
                    i = int(q.get("index", 0))
                    if not 0 <= i < len(parts):
                        return self._send(404, {"error": f"Anhang {i} nicht gefunden ({len(parts)} Anhänge)"})
                    data = parts[i].get_payload(decode=True) or b""
                    if len(data) > MAX_ATTACHMENT:
                        return self._send(413, {"error": f"Anhang zu groß ({len(data) // 1_000_000} MB)"})
                    return self._send(200, {"uid": uid, "index": i, "name": parts[i].get_filename() or f"anhang-{i}",
                                            "type": parts[i].get_content_type(), "size": len(data),
                                            "data_b64": base64.b64encode(data).decode()})
                text = body_text(msg)
                atts = [{"index": i, "name": p.get_filename(), "type": p.get_content_type(),
                         "size": len(p.get_payload(decode=True) or b"")} for i, p in enumerate(parts)]
                return self._send(200, {
                    "uid": uid, "date": str(msg.get("Date", "")), "from": _addr_list(msg.get("From")),
                    "to": _addr_list(msg.get("To")), "cc": _addr_list(msg.get("Cc")),
                    "reply_to": _addr_list(msg.get("Reply-To")), "subject": str(msg.get("Subject", "")),
                    "body": text[:MAX_BODY], "truncated": len(text) > MAX_BODY, "attachments": atts})
            if u.path.startswith("/drafts/"):
                with _lock:
                    d = _load("drafts.json", {}).get(u.path.rsplit("/", 1)[-1])
                return self._send(200, public(d)) if d else self._send(404, {"error": "nicht gefunden"})
            return self._send(404, {"error": "not found"})
        except (ValueError, KeyError) as e:
            return self._send(400, {"error": str(e)[:200]})
        except Exception as e:  # noqa: BLE001
            log.warning("GET %s: %s", u.path, type(e).__name__)
            return self._send(502, {"error": f"{type(e).__name__}: {str(e)[:200]}"})

    def do_POST(self):
        if self.path == "/internal/decide":
            if not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {INTERNAL_TOKEN}"):
                return self._send(401, {"error": "unauthorized"})
            p = self._json()
            if p.get("action") not in ("send", "cancel"):
                return self._send(400, {"error": "action"})
            return self._send(200, _decide(str(p.get("id", "")), p["action"]))
        if not self._auth():
            return
        try:
            p = self._json()
            if self.path == "/drafts":
                return self._send(200, create_draft(p))
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"error": str(e)[:200]})
        except Exception as e:  # noqa: BLE001
            log.warning("POST %s: %s", self.path, type(e).__name__)
            return self._send(502, {"error": f"{type(e).__name__}: {str(e)[:200]}"})


if __name__ == "__main__":
    os.makedirs(DATA, exist_ok=True)
    if NOTIFY_EVERY > 0:   # 0 = Hermes' own mail cron job tells the user instead
        threading.Thread(target=notifier, daemon=True).start()
    log.info("mail service for %s on :%d", ADDR, PORT)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
