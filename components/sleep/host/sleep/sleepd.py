#!/usr/bin/env python3
"""sleep controller: suspend when idle, wake on a timer, load the model on demand.

One process (systemd user service hermes-sleepd), stdlib only:
  * Model gate on :8000 (127.0.0.1 + 172.17.0.1). Every LLM client (Hermes, Hindsight, archivki, Paperless, cron)
    talks to it; it forwards to ninfer on 127.0.0.1:8010 and starts the ninfer container on demand (~45 s), holding
    the request meanwhile. Unloads the model after it was unused for a while and always before a suspend.
  * Signal listener (signal-cli SSE): any incoming message or typing indicator counts as activity; a real message
    pre-starts the model.
  * Sleep loop: when nothing is busy (see busy_reasons) it plans the next wake (poll interval by time of day,
    Hermes cron jobs, Home Assistant time triggers, Nemo's own wake requests), stops the model and suspends via the
    root helper /usr/local/sbin/hermes-sleep (RTC alarm + systemctl suspend).
  * After a wake: makes signal-cli reconnect at once (queued messages arrive), re-arms HA's automation timers
    (HA counts timers in monotonic time, which stands still during suspend), stays awake min_awake_s.

Settings: ~/sleep/config.json (merged over DEFAULTS). Manual control: ~/sleep/sleepctl. Nemo: ~/.hermes/sleep/.
"""
import http.client
import http.server
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

HOME = Path.home()
BASE = HOME / "sleep"
HELPER = "/usr/local/sbin/hermes-sleep"

DEFAULTS = {
    "enabled": False,               # False = dry run: plans and logs, never suspends (model on-demand works anyway)
    "day_start": "07:00", "day_end": "23:00",
    "poll_day_min": 5, "poll_night_min": 30,
    "idle_day_min": 10, "idle_night_min": 5,
    "min_awake_s": 45,              # after a timer wake: time for signal-cli to fetch queued messages
    "external_wake_min": 15,        # woken by WoL/power button: stay up so the owner can log in
    "boot_awake_min": 10,
    "wake_lead_s": 120,             # wake this long before a scheduled event
    "event_hold_s": 240,            # and stay at least this long after it
    "min_sleep_s": 150,             # don't suspend for less than this
    "model_idle_unload_min": 15,
    # one model at a time (each fills the GPU); "model" picks it, ~/ninfer-all/use-model switches. Clients may keep
    # asking for "qwen4": the gate puts the active model's id into their requests.
    "model": "qwen4",
    "models": {"qwen4": "ninfer-qwen4", "muse-glimmer-1.5": "ninfer-muse"},
    "model_start_timeout_s": 300,
    "backend": "127.0.0.1:8010",
    "listen": ["127.0.0.1:8000", "172.17.0.1:8000"],
    "signal_url": "http://127.0.0.1:8096",
    "ha_url": "http://127.0.0.1:8123",
    "ha_secrets": "~/homeassistant/secrets.env",
    "hermes_home": "~/.hermes",
    "cron_min_interval_min": 60,    # shorter Hermes interval jobs (watchdogs) don't wake the machine
    "ssh_idle_min": 20,
    "cpu_total_pct": 10.0,          # of all cores, averaged over the last minute
    "cpu_proc_pct": 50.0,           # of one core, any single process
    "busy_units_user": ["hermes-backup.service"],
    "busy_units_system": ["apt-daily.service", "apt-daily-upgrade.service", "fwupd-refresh.service"],
    "relay_status": "http://127.0.0.1:8099/status",
    "matter_guard": True,           # restart matter-server when a thermostat stays unavailable
    "matter_guard_min": 15,
    "climates": ["climate.heizung_buro", "climate.heizung_wohnzimmer", "climate.heizung_bad"],
    # ESP32 wake listener (~/esp-wake): a linked Signal device that sends WoL when a message arrives. While it is
    # healthy the timer is only a fallback.
    "esp_url": "",
    "poll_day_esp_min": 15, "poll_night_esp_min": 60,
}

HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "content-length", "host"}

LOCK = threading.RLock()


def log(*a):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), *a, flush=True)


def load_cfg() -> dict:
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads((BASE / "config.json").read_text()))
    except FileNotFoundError:
        pass
    except Exception as e:  # noqa: BLE001
        log("config.json unreadable, using defaults:", e)
    if cfg["model"] not in cfg["models"]:
        log(f"unknown model {cfg['model']!r} in config.json, using qwen4")
        cfg["model"] = "qwen4"
    cfg["model_container"] = cfg["models"][cfg["model"]]
    return cfg


CFG = load_cfg()
HERMES = Path(os.path.expanduser(CFG["hermes_home"]))
NEMO_DIR = HERMES / "sleep"


def write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except Exception:  # noqa: BLE001
        return default


def hm(s: str) -> tuple:
    h, m = s.split(":")[:2]
    return int(h), int(m)


def is_day(t: datetime) -> bool:
    start, end = hm(CFG["day_start"]), hm(CFG["day_end"])
    return start <= (t.hour, t.minute) < end


def fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%a %H:%M:%S")


def suspend_offset() -> float:
    """Seconds the system spent suspended since boot (BOOTTIME counts suspend, MONOTONIC doesn't)."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.clock_gettime(time.CLOCK_MONOTONIC)


def run(cmd: list, timeout: float = 60) -> tuple:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


# --------------------------------------------------------------------------------------------------- activity
class Activity:
    def __init__(self):
        self.inflight = 0
        self.pending = 0            # requests waiting at the gate while a suspend is being prepared
        self.last = time.time()
        self.last_what = "start"
        self.last_model_use = time.time()
        self.callers = {}

    def touch(self, what: str):
        with LOCK:
            self.last, self.last_what = time.time(), what


ACT = Activity()


# --------------------------------------------------------------------------------------------------- model
class Model:
    """Start/stop the ninfer container. State: down, starting, up, stopping, failed."""

    def __init__(self):
        self.cv = threading.Condition(LOCK)
        self.state = "up" if self.probe() else "down"
        self.started_at = 0.0
        self.fail_at = 0.0
        self.fail_why = ""
        self.started_by = ""
        self.last_start_s = None

    def probe(self, timeout: float = 2) -> bool:
        host, port = CFG["backend"].rsplit(":", 1)
        try:
            c = http.client.HTTPConnection(host, int(port), timeout=timeout)
            c.request("GET", "/v1/models")
            ok = c.getresponse().status == 200
            c.close()
            return ok
        except Exception:  # noqa: BLE001
            return False

    def container_status(self) -> str:
        rc, out = run(["docker", "inspect", "-f", "{{.State.Status}}", CFG["model_container"]], 15)
        return out if rc == 0 else "missing"

    def gpu_used_mib(self) -> int:
        rc, out = run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], 15)
        try:
            return int(out.split()[0]) if rc == 0 else 0
        except (ValueError, IndexError):
            return 0

    def _start(self):
        t0 = time.time()
        why = ""
        try:
            st = self.container_status()
            if st != "running":
                used = self.gpu_used_mib()
                if desktop_busy():
                    why = "desktop running (its GPU memory blocks the model start)"
                elif used > 1500:
                    why = f"GPU memory in use ({used} MiB, desktop?)"
                else:
                    rc, out = run(["docker", "start", CFG["model_container"]], 60)
                    if rc != 0:
                        why = f"docker start failed: {out[:200]}"
            while not why:
                if self.probe():
                    break
                if time.time() - t0 > CFG["model_start_timeout_s"]:
                    why = "not ready in time"
                elif self.container_status() not in ("running", "restarting"):
                    why = "container stopped during start"
                time.sleep(1)
        except Exception as e:  # noqa: BLE001
            why = str(e)
        with self.cv:
            if why:
                self.state, self.fail_at, self.fail_why = "failed", time.time(), why
                log("model start FAILED:", why)
            else:
                self.state, self.started_at = "up", time.time()
                self.last_start_s = round(time.time() - t0, 1)
                ACT.last_model_use = time.time()
                log(f"model up after {self.last_start_s}s (started by {self.started_by})")
            self.cv.notify_all()

    def prestart(self, by: str):
        with self.cv:
            if self.state in ("up", "starting", "stopping") or GATE_HOLD.is_set():
                return
            if self.state == "failed" and time.time() - self.fail_at < 60:
                return
            self.state, self.started_by = "starting", by
            log("model starting, requested by", by)
            threading.Thread(target=self._start, daemon=True).start()

    def ensure_up(self, by: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        with self.cv:
            while True:
                if self.state == "up":
                    return True
                if self.state in ("down", "failed"):
                    if self.state == "failed" and time.time() - self.fail_at < 30:
                        return False
                    self.state, self.started_by = "starting", by
                    log("model starting, requested by", by)
                    threading.Thread(target=self._start, daemon=True).start()
                left = deadline - time.time()
                if left <= 0:
                    return False
                self.cv.wait(min(left, 5))

    def mark_down(self):
        with self.cv:
            if self.state == "up" and not self.probe():
                log("model backend not reachable, marking down")
                self.state = "down"

    def stop(self, why: str) -> bool:
        with self.cv:
            if self.state not in ("up", "failed") or ACT.inflight:
                return self.state == "down"
            self.state = "stopping"
        rc, out = run(["docker", "stop", "-t", "30", CFG["model_container"]], 90)
        with self.cv:
            self.state = "down"
            self.cv.notify_all()
        log(f"model stopped ({why})" + ("" if rc == 0 else f" docker stop rc={rc}: {out[:200]}"))
        return True


# --------------------------------------------------------------------------------------------------- gate
GATE_HOLD = threading.Event()        # set while a suspend is prepared/active: new requests wait
MODELS_CACHE = BASE / "models-cache.json"
_CALLERS: dict = {"t": 0.0, "map": {}}


def caller_name(ip: str) -> str:
    if ip in ("127.0.0.1", "::1"):
        return "host"
    if time.time() - _CALLERS["t"] > 300 or ip not in _CALLERS["map"]:
        rc, out = run(["sh", "-c", "docker ps -q | xargs -r docker inspect -f "
                                   "'{{.Name}}{{range .NetworkSettings.Networks}} {{.IPAddress}}{{end}}'"], 20)
        m = {}
        for line in out.splitlines():
            parts = line.split()
            for p in parts[1:]:
                m[p] = parts[0].lstrip("/")
        m.setdefault(ip, ip)
        _CALLERS.update(t=time.time(), map=m)
    return _CALLERS["map"].get(ip, ip)


class Gate(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "model-gate"

    def log_message(self, *_):
        pass

    def _json(self, code: int, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> bytes:
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            out = b""
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    return out
                out += self.rfile.read(size)
                self.rfile.readline()
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def do_GET(self):
        self.route()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    def route(self):
        path = self.path
        if path.startswith("/gate/"):
            return self.gate_api(path)
        body = self._body()
        who = caller_name(self.client_address[0])
        if self.command == "GET" and path.rstrip("/") in ("/v1/models", "/models"):
            # model list: never counts as activity, never starts the model (answered from cache while it is down)
            if MODEL.state == "up":
                try:
                    return self.proxy(body)
                except Exception:  # noqa: BLE001
                    if self._sent:
                        return
            cached = read_json(MODELS_CACHE, None)
            if cached is not None:
                return self._json(200, cached)
        with LOCK:
            ACT.pending += 1
        try:
            while GATE_HOLD.is_set():          # suspend in preparation or in progress: wait for the wake
                GATE_HOLD_RELEASED.wait(5)
        finally:
            with LOCK:
                ACT.pending -= 1
        with LOCK:
            ACT.inflight += 1
            ACT.last_model_use = time.time()
            ACT.callers[who] = ACT.callers.get(who, 0) + 1
        ACT.touch(f"model request from {who}")
        try:
            if not MODEL.ensure_up(who, CFG["model_start_timeout_s"]):
                return self._json(503, {"error": {"message": f"model not available: {MODEL.fail_why or 'starting'}",
                                                  "type": "model_unavailable"}})
            for attempt in (1, 2):
                try:
                    return self.proxy(body)
                except (ConnectionRefusedError, http.client.RemoteDisconnected) as e:
                    if attempt == 2 or self._sent:
                        raise
                    log("backend refused, re-checking model:", e)
                    MODEL.mark_down()
                    if not MODEL.ensure_up(who, CFG["model_start_timeout_s"]):
                        return self._json(503, {"error": {"message": "model not available", "type": "model_unavailable"}})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            log("gate error:", repr(e))
            if not self._sent:
                try:
                    self._json(502, {"error": {"message": f"gate: {e}", "type": "gate_error"}})
                except Exception:  # noqa: BLE001
                    pass
        finally:
            with LOCK:
                ACT.inflight = max(0, ACT.inflight - 1)
                ACT.last_model_use = time.time()
            ACT.touch(f"model request from {who} done")

    _sent = False

    @staticmethod
    def for_active_model(body: bytes) -> bytes:
        """The server only accepts its own model id; whatever name the client sent is replaced by the active one."""
        try:
            d = json.loads(body)
            if isinstance(d, dict) and d.get("model") not in (None, "", CFG["model"]):
                d["model"] = CFG["model"]
                return json.dumps(d, ensure_ascii=False).encode()
        except (ValueError, UnicodeError):
            pass
        return body

    def proxy(self, body: bytes):
        if body and self.command == "POST":
            body = self.for_active_model(body)
        host, port = CFG["backend"].rsplit(":", 1)
        conn = http.client.HTTPConnection(host, int(port), timeout=1800)
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers["Host"] = CFG["backend"]
        if body or self.command in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = str(len(body))
        try:
            conn.request(self.command, self.path, body=body or None, headers=headers)
            resp = conn.getresponse()
            self._sent = True
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() not in HOP and k.lower() not in ("server", "date"):
                    self.send_header(k, v)
            length = resp.getheader("Content-Length")
            if length is not None:
                data = resp.read()
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                if self.command == "GET" and self.path.rstrip("/") in ("/v1/models", "/models") and resp.status == 200:
                    try:
                        write_json(MODELS_CACHE, json.loads(data))
                    except Exception:  # noqa: BLE001
                        pass
                return
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        finally:
            conn.close()

    def gate_api(self, path: str):
        u = urllib.parse.urlparse(path)
        if u.path == "/gate/model":                      # cheap: is the model loaded right now?
            return self._json(200, {"state": MODEL.state, "hold": GATE_HOLD.is_set(), "model": CFG["model"]})
        if u.path == "/gate/status":
            return self._json(200, STATUS.snapshot())
        if u.path == "/gate/ready":                      # block until the model is up (used by qwen_pick)
            wait = float(urllib.parse.parse_qs(u.query).get("wait", ["120"])[0])
            who = caller_name(self.client_address[0])
            while GATE_HOLD.is_set():
                GATE_HOLD_RELEASED.wait(5)
            ok = MODEL.ensure_up(who, min(wait, CFG["model_start_timeout_s"]))
            return self._json(200 if ok else 503, {"ready": ok, "state": MODEL.state})
        return self._json(404, {"error": "unknown"})


GATE_HOLD_RELEASED = threading.Event()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64


def serve(addr: str):
    host, port = addr.rsplit(":", 1)
    while True:
        try:
            srv = Server((host, int(port)), Gate)
            log("gate listening on", addr)
            srv.serve_forever()
        except OSError as e:
            log(f"gate cannot bind {addr} ({e}); retry in 10 s")
            time.sleep(10)


# --------------------------------------------------------------------------------------------------- signal
def signal_listener():
    url = CFG["signal_url"].rstrip("/") + "/api/v1/events"
    while True:
        try:
            with urllib.request.urlopen(url, timeout=600) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    try:
                        env = (json.loads(line[5:]) or {}).get("envelope") or {}
                    except ValueError:
                        continue
                    dm = env.get("dataMessage") or {}
                    typing = (env.get("typingMessage") or {}).get("action")
                    if dm:
                        ACT.touch("signal message")
                        if (dm.get("message") or dm.get("attachments")) and not dm.get("reaction"):
                            MODEL.prestart("signal message")
                    elif typing == "STARTED":
                        ACT.touch("signal typing")
                    # receipts/sync messages don't count: read receipts queue up while asleep and would keep
                    # every wake up for the full idle time
        except Exception:  # noqa: BLE001
            time.sleep(3)


# --------------------------------------------------------------------------------------------------- cpu
class Cpu:
    def __init__(self):
        self.samples = deque(maxlen=10)
        self.hz = os.sysconf("SC_CLK_TCK")
        self.me = os.getpid()

    @staticmethod
    def _total():
        f = open("/proc/stat").readline().split()[1:]
        v = list(map(int, f))
        idle = v[3] + v[4]
        return sum(v[:8]), idle

    def _procs(self):
        out = {}
        for d in os.listdir("/proc"):
            if not d.isdigit():
                continue
            try:
                s = open(f"/proc/{d}/stat").read()
                r = s.rfind(")")
                f = s[r + 2:].split()
                out[int(d)] = (int(f[11]) + int(f[12]), s[s.find("(") + 1:r])
            except (OSError, IndexError, ValueError):
                pass
        return out

    def sample(self):
        self.samples.append((time.monotonic(), self._total(), self._procs()))

    def reset(self):
        self.samples.clear()

    def busy(self):
        if len(self.samples) < 3:
            return None
        t0, (tot0, idle0), p0 = self.samples[0]
        t1, (tot1, idle1), p1 = self.samples[-1]
        if t1 - t0 < 25:
            return None
        dt, didle = tot1 - tot0, idle1 - idle0
        total = 100.0 * (dt - didle) / dt if dt > 0 else 0.0
        if total > CFG["cpu_total_pct"]:
            return f"CPU {total:.0f}% total"
        wall = (t1 - t0) * self.hz
        top = None
        for pid, (ticks, name) in p1.items():
            if pid == self.me or pid not in p0:
                continue
            pct = 100.0 * (ticks - p0[pid][0]) / wall
            if pct > CFG["cpu_proc_pct"] and (top is None or pct > top[0]):
                top = (pct, name, pid)
        if top:
            return f"process {top[1]} ({top[2]}) {top[0]:.0f}% CPU"
        return None


CPU = Cpu()


# --------------------------------------------------------------------------------------------------- HA
def ha_token() -> str:
    try:
        for line in Path(os.path.expanduser(CFG["ha_secrets"])).read_text().splitlines():
            if line.startswith("HASS_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def ha(method: str, path: str, body=None, timeout: float = 10):
    req = urllib.request.Request(CFG["ha_url"].rstrip("/") + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {ha_token()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def parse_offset(off) -> float:
    if not off:
        return 0.0
    if isinstance(off, (int, float)):
        return float(off)
    if isinstance(off, dict):
        return off.get("hours", 0) * 3600 + off.get("minutes", 0) * 60 + off.get("seconds", 0)
    s = str(off).strip()
    sign = -1 if s.startswith("-") else 1
    parts = [float(x) for x in s.lstrip("+-").split(":")]
    while len(parts) < 3:
        parts.append(0.0)
    return sign * (parts[0] * 3600 + parts[1] * 60 + parts[2])


def next_daily(hhmmss: str, now: datetime, weekdays=None) -> float:
    parts = [int(float(x)) for x in hhmmss.split(":")]
    while len(parts) < 3:
        parts.append(0)
    base = now.replace(hour=parts[0], minute=parts[1], second=parts[2], microsecond=0)
    names = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    for add in range(0, 8):
        t = base + timedelta(days=add)
        if t <= now - timedelta(seconds=CFG["event_hold_s"]):
            continue
        if weekdays and names[t.weekday()] not in weekdays:
            continue
        return t.timestamp()
    return 0.0


def ha_events(now: datetime) -> list:
    """Upcoming time-trigger points of enabled HA automations: [(ts, label)]."""
    states = {s["entity_id"]: s for s in ha("GET", "/api/states", timeout=15)}
    out = []
    for eid, s in states.items():
        if not eid.startswith("automation.") or s.get("state") != "on" or not s["attributes"].get("id"):
            continue
        try:
            conf = ha("GET", f"/api/config/automation/config/{s['attributes']['id']}")
        except Exception:  # noqa: BLE001
            continue
        name = s["attributes"].get("friendly_name", eid)
        trig = conf.get("triggers") or conf.get("trigger") or []
        for t in trig if isinstance(trig, list) else [trig]:
            kind = t.get("trigger") or t.get("platform")
            if kind == "time":
                ats = t.get("at")
                wd = t.get("weekday")
                wd = [wd] if isinstance(wd, str) else wd
                for at in ats if isinstance(ats, list) else [ats]:
                    off = 0.0
                    if isinstance(at, dict):
                        off, at = parse_offset(at.get("offset")), at.get("entity_id")
                    if not isinstance(at, str):
                        continue
                    ts = 0.0
                    if re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", at):
                        ts = next_daily(at, now, wd)
                    elif at in states:
                        st = states[at]
                        a = st["attributes"]
                        if at.startswith("input_datetime."):
                            if a.get("has_time") and not a.get("has_date"):
                                ts = next_daily(st["state"], now, wd)
                            elif a.get("has_date") and a.get("has_time"):
                                ts = float(a.get("timestamp") or 0)
                        else:
                            try:
                                ts = datetime.fromisoformat(st["state"]).timestamp()
                            except ValueError:
                                ts = 0.0
                    if ts:
                        out.append((ts + off, f"HA: {name}"))
            elif kind == "sun":
                sun = states.get("sun.sun", {}).get("attributes", {})
                key = "next_rising" if t.get("event") == "sunrise" else "next_setting"
                try:
                    out.append((datetime.fromisoformat(sun[key]).timestamp() + parse_offset(t.get("offset")),
                                f"HA: {name}"))
                except (KeyError, ValueError):
                    pass
    return out


# --------------------------------------------------------------------------------------------------- events
def cron_events() -> list:
    out = []
    data = read_json(HERMES / "cron" / "jobs.json", {})
    for j in data.get("jobs", data if isinstance(data, list) else []):
        if not j.get("enabled") or not j.get("next_run_at"):
            continue
        sch = j.get("schedule") or {}
        if sch.get("kind") == "interval" and float(sch.get("minutes") or 0) < CFG["cron_min_interval_min"]:
            continue
        try:
            label = ("Nemo-Skript: " if j.get("no_agent") else "Nemo-Aufgabe: ") + str(j.get("name"))
            out.append((datetime.fromisoformat(j["next_run_at"]).timestamp(), label))
        except ValueError:
            pass
    return out


def nemo_requests(now: float) -> dict:
    """~/.hermes/sleep/requests.json from Nemo's tool, validated: wakes within 14 days, stay-awake max 12 h."""
    raw = read_json(NEMO_DIR / "requests.json", {})
    wakes = []
    for w in (raw.get("wakes") or [])[:50]:
        try:
            ts = float(w["at_ts"])
        except (KeyError, TypeError, ValueError):
            continue
        if now - CFG["event_hold_s"] < ts < now + 14 * 86400:
            wakes.append((ts, "Nemo: " + str(w.get("reason", ""))[:80]))
    stay = raw.get("stay_awake") or {}
    try:
        until = min(float(stay.get("until_ts", 0)), now + 12 * 3600)
    except (TypeError, ValueError):
        until = 0.0
    return {"wakes": wakes, "stay_until": until, "stay_reason": str(stay.get("reason", ""))[:80]}


class Events:
    def __init__(self):
        self.ha = []
        self.ha_t = 0.0
        self.ha_err = ""

    def all(self, force_ha: bool = False) -> list:
        now = time.time()
        if force_ha or now - self.ha_t > 600 or not self.ha:
            try:
                self.ha, self.ha_err = ha_events(datetime.now()), ""
            except Exception as e:  # noqa: BLE001
                self.ha_err = str(e)[:200]
            self.ha_t = now
        evs = cron_events() + self.ha + nemo_requests(now)["wakes"]
        # HA daily times were computed at fetch time; roll past ones forward by a day
        res = []
        for ts, label in evs:
            while label.startswith("HA:") and ts < now - CFG["event_hold_s"]:
                ts += 86400
            res.append((ts, label))
        return sorted(res)


EVENTS = Events()


# --------------------------------------------------------------------------------------------------- busy checks
def ssh_busy():
    rc, out = run(["who"], 10)
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 2 or not parts[1].startswith("pts/"):
            continue
        try:
            st = os.stat("/dev/" + parts[1])
        except OSError:
            continue
        idle = time.time() - max(st.st_atime, st.st_mtime)
        if idle < CFG["ssh_idle_min"] * 60:
            return f"SSH session {parts[1]} active ({int(idle // 60)} min idle)"
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                cmd = open(f"/proc/{d}/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
            except OSError:
                continue
            if re.match(r"sshd(-session)?: \S+@notty", cmd):
                return "SSH session without terminal (scp/sftp)"
    return None


def units_busy():
    for scope, units in (("--user", CFG["busy_units_user"]), ("--system", CFG["busy_units_system"])):
        for u in units:
            rc, out = run(["systemctl", scope, "show", "-p", "ActiveState", "--value", u], 10)
            if out.strip() in ("active", "activating", "deactivating", "reloading"):
                return f"{u} running"
    return None


def inhibitors_busy():
    rc, out = run(["busctl", "--json=short", "call", "org.freedesktop.login1", "/org/freedesktop/login1",
                   "org.freedesktop.login1.Manager", "ListInhibitors"], 10)
    if rc != 0:
        return None
    for what, who, why, mode, *_ in json.loads(out).get("data", [[]])[0]:
        if mode == "block" and "sleep" in what.split(":"):
            return f"sleep inhibitor: {who} ({why})"[:120]
    return None


def relay_busy():
    try:
        with urllib.request.urlopen(CFG["relay_status"], timeout=3) as r:
            if json.load(r).get("busy"):
                return "Claude relay run in progress"
    except Exception:  # noqa: BLE001
        pass
    return None


def desktop_busy():
    rc, out = run(["systemctl", "is-active", "display-manager.service"], 10)
    return "desktop (GDM) running" if out.strip() == "active" else None


class Wake:
    """Why the machine is awake right now."""

    def __init__(self):
        self.boot = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
        self.hold_until = self.boot + CFG["boot_awake_min"] * 60
        self.hold_why = "just booted"
        self.awake_since = time.time()
        self.planned = 0.0


WAKE = Wake()


def override() -> dict:
    return read_json(BASE / "override.json", {})


def app_holds(now: float) -> list:
    """~/sleep/holds/*.json from local apps (e.g. BookHawk while it reads photos): {"until": ts, "why": text},
    at most 12 h ahead; files of finished holds are ignored."""
    out = []
    for f in sorted((BASE / "holds").glob("*.json")):
        h = read_json(f, {})
        try:
            until = min(float(h.get("until", 0)), now + 12 * 3600)
        except (TypeError, ValueError, AttributeError):
            continue
        if until > now:
            out.append(f"{str(h.get('why') or f.stem)[:80]} (until {fmt(until)})")
    return out


def busy_reasons(now: float, quick: bool = False) -> list:
    r = []
    ov = override()
    if ov.get("mode") == "off":
        r.append("auto-sleep switched off (sleepctl off)")
    if float(ov.get("awake_until", 0)) > now:
        r.append(f"sleepctl stay until {fmt(float(ov['awake_until']))}")
    if WAKE.hold_until > now:
        r.append(f"{WAKE.hold_why} (until {fmt(WAKE.hold_until)})")
    with LOCK:
        if ACT.inflight or ACT.pending:
            r.append(f"{ACT.inflight + ACT.pending} model request(s) running")
    if MODEL.state in ("starting", "stopping"):
        r.append(f"model {MODEL.state}")
    idle_limit = (CFG["idle_day_min"] if is_day(datetime.now()) else CFG["idle_night_min"]) * 60
    if now - ACT.last < idle_limit:
        r.append(f"recent activity: {ACT.last_what} ({int(now - ACT.last)} s ago)")
    for ts, label in EVENTS.all():
        if ts - CFG["wake_lead_s"] <= now <= ts + CFG["event_hold_s"]:
            r.append(f"scheduled: {label} at {fmt(ts)}")
            break
    nr = nemo_requests(now)
    if nr["stay_until"] > now:
        r.append(f"Nemo stays awake until {fmt(nr['stay_until'])}: {nr['stay_reason']}")
    r += app_holds(now)
    if quick:
        return r
    for check in (ssh_busy, desktop_busy, relay_busy, units_busy, inhibitors_busy, CPU.busy):
        try:
            x = check()
        except Exception as e:  # noqa: BLE001
            x = f"{check.__name__} failed: {e}"
        if x:
            r.append(x)
    return r


ESP = {"t": 0.0, "status": None}


def esp_status(max_age: float = 60):
    """The ESP wake listener's /status, cached; None if not configured or unreachable."""
    if not CFG["esp_url"]:
        return None
    if time.time() - ESP["t"] > max_age:
        try:
            with urllib.request.urlopen(CFG["esp_url"], timeout=3) as r:
                ESP["status"] = json.load(r)
        except Exception:  # noqa: BLE001
            ESP["status"] = None
        ESP["t"] = time.time()
    return ESP["status"]


def esp_healthy() -> bool:
    s = esp_status()
    return bool(s and s.get("connected") and 0 <= s.get("last_rx_s", 999) < 120)


def plan_wake(now: float, fresh: bool = False):
    """Next wake: the poll interval for this time of day, the next day start, or an event (minus lead)."""
    t = datetime.fromtimestamp(now)
    esp = esp_healthy()
    if esp:
        poll = (CFG["poll_day_esp_min"] if is_day(t) else CFG["poll_night_esp_min"]) * 60
    else:
        poll = (CFG["poll_day_min"] if is_day(t) else CFG["poll_night_min"]) * 60
    cands = [(now + poll, ("fallback poll, ESP listens" if esp else "poll") + (" (day)" if is_day(t) else " (night)"))]
    if not is_day(t):
        h, m = hm(CFG["day_start"])
        ds = t.replace(hour=h, minute=m, second=0, microsecond=0)
        if ds <= t:
            ds += timedelta(days=1)
        cands.append((ds.timestamp(), "day start"))
    for ts, label in EVENTS.all(force_ha=fresh):
        w = ts - CFG["wake_lead_s"]
        if w > now:
            cands.append((w, label))
    return min(cands)


# --------------------------------------------------------------------------------------------------- status
class Status:
    def __init__(self):
        self.reasons = []
        self.plan = None
        self.dry_logged = ""
        self.last_sleep = None
        self.notes = []

    def snapshot(self) -> dict:
        now = time.time()
        hist = history(24)
        asleep = sum(min(h["wake"], now) - max(h["sleep"], now - 86400) for h in hist)
        return {
            "enabled": CFG["enabled"], "now": fmt(now),
            "awake_since": fmt(WAKE.awake_since), "busy": self.reasons,
            "would_wake_at": fmt(self.plan[0]) if self.plan else None,
            "would_wake_for": self.plan[1] if self.plan else None,
            "model": {"state": MODEL.state, "fail": MODEL.fail_why, "last_start_s": MODEL.last_start_s,
                      "inflight": ACT.inflight, "last_use": fmt(ACT.last_model_use), "callers": ACT.callers},
            "last_activity": {"what": ACT.last_what, "at": fmt(ACT.last)},
            "upcoming": [{"at": fmt(ts), "what": label} for ts, label in EVENTS.all() if now - 60 < ts < now + 86400][:20],
            "ha_error": EVENTS.ha_err,
            "settings": {k: CFG[k] for k in ("day_start", "day_end", "poll_day_min", "poll_night_min",
                                             "idle_day_min", "idle_night_min")},
            "last_24h": {"sleeps": len(hist), "asleep_h": round(asleep / 3600, 1)},
            "esp": esp_status(),
            "notes": self.notes[-10:],
        }


STATUS = Status()


def history(hours: float) -> list:
    out = []
    cutoff = time.time() - hours * 3600
    try:
        for line in (BASE / "history.jsonl").read_text().splitlines()[-2000:]:
            h = json.loads(line)
            if h.get("wake", 0) > cutoff:
                out.append(h)
    except (OSError, ValueError):
        pass
    return out


def publish_status():
    try:
        NEMO_DIR.mkdir(exist_ok=True)
        write_json(NEMO_DIR / "status.json", STATUS.snapshot())
    except Exception as e:  # noqa: BLE001
        log("status write failed:", e)


# --------------------------------------------------------------------------------------------------- after wake
def after_wake(slept_from: float, planned: float, offset_gain: float):
    now = time.time()
    external = planned and now < planned - 60
    via_esp = False
    if external and CFG["esp_url"]:
        for _ in range(8):                         # the network needs a few seconds after resume
            s = esp_status(max_age=0)
            if s is not None:
                by = s.get("last_wol_by")             # older firmware: no field, guess from the last message
                via_esp = 0 <= s.get("last_wol_s", -1) <= 120 and (
                    by == "signal" if by is not None else 0 <= s.get("last_urgent_s", -1) <= 120)
                break
            time.sleep(1)
    log(f"woke after {offset_gain / 60:.1f} min" + (" (Signal message via ESP)" if via_esp else
                                                    " (EXTERNAL wake: WoL/power button?)" if external else ""))
    with open(BASE / "history.jsonl", "a") as f:
        f.write(json.dumps({"sleep": round(slept_from), "wake": round(now), "planned": round(planned),
                            "external": bool(external and not via_esp), "esp": via_esp}) + "\n")
    WAKE.awake_since = now
    if via_esp:
        WAKE.hold_until, WAKE.hold_why = now + CFG["min_awake_s"] + 30, "woken by the ESP: Signal message"
    elif external:
        WAKE.hold_until, WAKE.hold_why = now + CFG["external_wake_min"] * 60, "woken from outside"
    else:
        WAKE.hold_until, WAKE.hold_why = now + CFG["min_awake_s"], "timer wake: reading Signal"
    CPU.reset()
    # signal-cli's websocket to Signal died during the suspend; kill it so it reconnects now, not in a minute
    rc, out = run(["sudo", "-n", HELPER, "kick-signal"], 20)
    if rc != 0:
        log("kick-signal failed, restarting signal-cli instead:", out[:200])
        run(["docker", "restart", "signal-cli"], 60)
    threading.Thread(target=rearm_ha, daemon=True).start()


def rearm_ha():
    """HA arms time triggers with loop.call_at (monotonic clock, frozen during suspend): reload re-arms them."""
    for _ in range(12):
        try:
            ha("POST", "/api/services/automation/reload", {}, timeout=30)
            log("HA automations re-armed")
            return
        except Exception:  # noqa: BLE001
            time.sleep(5)
    log("HA automation reload failed")


# --------------------------------------------------------------------------------------------------- matter guard
MATTER = {"last_restart": 0.0}


def matter_guard():
    if not CFG["matter_guard"] or time.time() - MATTER["last_restart"] < 2 * 3600:
        return
    try:
        bad = []
        for e in CFG["climates"]:
            s = ha("GET", f"/api/states/{e}")
            if s["state"] == "unavailable":
                since = datetime.fromisoformat(s["last_changed"]).timestamp()
                if time.time() - since > CFG["matter_guard_min"] * 60:
                    bad.append(e)
    except Exception:  # noqa: BLE001
        return
    if bad and time.time() - WAKE.awake_since > 120:
        MATTER["last_restart"] = time.time()
        log("matter guard: unavailable", bad, "-> restarting matter-server")
        STATUS.notes.append(f"{fmt(time.time())} matter-server restarted ({', '.join(bad)} unavailable)")
        run(["docker", "restart", "matter-server"], 90)


# --------------------------------------------------------------------------------------------------- main loop
SLEEP_BACKOFF = {"until": 0.0}


def go_to_sleep(now: float, wake_at: float, why: str):
    log(f"idle -> sleep until {fmt(wake_at)} ({why})")
    GATE_HOLD_RELEASED.clear()
    GATE_HOLD.set()
    resumed = False
    try:
        if not MODEL.stop("going to sleep"):
            log("sleep aborted: model busy")
            return
        late = [] if why.startswith("test") else busy_reasons(time.time(), quick=True)
        with LOCK:
            if ACT.pending or ACT.inflight:
                late.append("model request arrived")
        if late:
            log("sleep aborted:", late)
            return
        if wake_at - time.time() < 60:
            return
        before = suspend_offset()
        t_sleep = time.time()
        rc, out = run(["sudo", "-n", HELPER, "suspend", str(int(wake_at))], 60)
        if rc != 0:
            log("suspend helper failed:", out[:300])
            STATUS.notes.append(f"{fmt(time.time())} suspend failed: {out[:120]}")
            SLEEP_BACKOFF["until"] = time.time() + 600
            return
        # monotonic deadline: the wall clock jumps by the whole sleep on resume and would end the loop before the
        # check below ever sees the gain (that bug skipped after_wake for every sleep > 2 min on 2026-12-21/22)
        t_end = time.monotonic() + 120
        while True:
            gain = suspend_offset() - before
            if gain > 2:
                resumed = True
                after_wake(t_sleep, wake_at, gain)
                break
            if time.monotonic() >= t_end:
                break
            time.sleep(0.5)
        if not resumed:
            log("suspend did not happen within 120 s")
            SLEEP_BACKOFF["until"] = time.time() + 600
    finally:
        GATE_HOLD.clear()
        GATE_HOLD_RELEASED.set()


def main_loop():
    last_offset = suspend_offset()
    last_guard = 0.0
    while True:
        try:
            CPU.sample()
            now = time.time()
            off = suspend_offset()
            if off - last_offset > 2:                  # suspended by someone else (manual systemctl suspend)
                after_wake(now - (off - last_offset), 0, off - last_offset)
            last_offset = off
            # unload an unused model even while awake (GPU ~14 W, 9.5 GB pinned RAM)
            if (MODEL.state == "up" and not ACT.inflight and not desktop_busy()
                    and now - ACT.last_model_use > CFG["model_idle_unload_min"] * 60):
                MODEL.stop(f"unused for {CFG['model_idle_unload_min']} min")
            if now - last_guard > 60:
                last_guard = now
                matter_guard()
            # load the model shortly before a Nemo agent task, so its memory lookup gets the full pipeline
            if MODEL.state in ("down", "failed"):
                for ts, label in cron_events():
                    if label.startswith("Nemo-Aufgabe") and 0 < ts - now < 100:
                        MODEL.prestart(label)
                        break
            reasons = busy_reasons(now)
            STATUS.reasons = reasons
            STATUS.plan = plan_wake(now) if not reasons else None
            test = override().get("test_sleep") or {}
            if test and now - float(test.get("asked", 0)) < 60 and not ACT.inflight:
                ov = override()
                ov.pop("test_sleep", None)
                write_json(BASE / "override.json", ov)
                go_to_sleep(now, now + max(60, int(test.get("seconds", 90))), "test (sleepctl test)")
                last_offset = suspend_offset()
            elif not reasons and now > SLEEP_BACKOFF["until"]:
                wake_at, why = STATUS.plan
                if wake_at - now >= CFG["min_sleep_s"]:
                    if CFG["enabled"]:
                        wake_at, why = plan_wake(now, fresh=True)
                        go_to_sleep(now, wake_at, why)
                        last_offset = suspend_offset()
                    else:
                        key = f"{why}"
                        if STATUS.dry_logged != key:
                            log(f"DRY RUN: would sleep now until {fmt(wake_at)} ({why})")
                            STATUS.dry_logged = key
            elif reasons:
                STATUS.dry_logged = ""
            publish_status()
        except Exception as e:  # noqa: BLE001
            log("main loop error:", repr(e))
        time.sleep(10)


MODEL = Model()


def main():
    log(f"sleepd start (enabled={CFG['enabled']}, model {MODEL.state})")
    NEMO_DIR.mkdir(exist_ok=True)
    GATE_HOLD_RELEASED.set()
    for addr in CFG["listen"]:
        threading.Thread(target=serve, args=(addr,), daemon=True).start()
    threading.Thread(target=signal_listener, daemon=True).start()
    main_loop()


if __name__ == "__main__":
    sys.exit(main())
