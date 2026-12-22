"""Signal voice proxy: sits between Hermes and the signal-cli HTTP daemon.

Hermes sends TTS voice replies to Signal as Ogg/Opus, which Signal on iOS cannot play. For every JSON-RPC "send"
whose attachments include Ogg/Opus audio, this converts the audio to AAC (.m4a, what Signal's own voice notes use)
into /outbox (shared with signal-cli) and sets voiceNote=true, so it arrives as a normal voice message.
Everything else (other RPC calls, the SSE event stream) is passed through unchanged, with one exception:
when the machine just woke up and the model is still loading (~45 s, see ~/sleep), an incoming message is held back
from Hermes until the model is ready (Hermes gives its memory lookup only 8 s, which a cold model would miss), and
the owner sees "typing..." meanwhile.
"""
import asyncio, json, logging, os, time, uuid
from aiohttp import web, ClientSession, ClientTimeout

UP = os.environ.get("UPSTREAM", "http://signal-cli:8080").rstrip("/")
GATE = os.environ.get("MODEL_GATE", "").rstrip("/")      # sleep controller's model gate; empty = never hold
OWNER = os.environ.get("OWNER", "")                      # gets the typing indicator while a message is held
OUT = "/outbox"
log = logging.getLogger("voiceproxy")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


async def to_m4a(src: str) -> str | None:
    dst = f"{OUT}/voice-{uuid.uuid4().hex[:12]}.m4a"
    p = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "44100",
        "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", dst,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await p.communicate()
    if p.returncode != 0 or not os.path.exists(dst):
        log.warning("ffmpeg failed for %s: %s", os.path.basename(src), err.decode()[-200:])
        return None
    return dst


def is_opus(path: str) -> bool:
    if not isinstance(path, str) or path.startswith("data:"):
        return False
    if path.lower().endswith((".ogg", ".opus", ".oga")):
        return True
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"OggS"
    except OSError:
        return False


# Hermes hard-codes a few English failure notices (agent/turn_failure_copy.py and the gateway's interrupt
# lines); the owner wants German only. Exact texts -> German; anything else passes unchanged.
import re as _re
DE_NOTICES = [
    ("This turn did not complete. Some actions may already have run; verify their effects before resending.",
     "⚠️ Das hat nicht geklappt, ich bin mittendrin hängen geblieben. Einiges kann schon passiert sein – frag mich kurz, was erledigt ist, bevor du es nochmal schickst."),
    ("Your request was not processed. Send it again if you still want me to carry it out.",
     "⚠️ Das hat nicht geklappt, es ist nichts passiert. Schick es bitte einfach nochmal."),
    ("An automated delivery was interrupted and was not run again. Some actions may already have run; verify their effects.",
     "⚠️ Eine automatische Aufgabe wurde unterbrochen und nicht wiederholt. Einiges kann schon passiert sein."),
]
DE_PATTERNS = [
    # agent/turn_failure_copy.py exhausted_copy(): "<label> didn't respond in time on any of 3 attempts — ... Provider said: ..."
    (_re.compile(r"^\S.*? (?:didn't respond in time on any of|returned a server error on all|reported it was overloaded on all|"
                 r"rate-limited every one of|didn't answer after) (\d+) attempts — .*\Z", _re.S),
     lambda m: f"⏳ Das Sprachmodell hat auf {m.group(1)} Versuche nicht geantwortet – es startet vermutlich gerade neu. "
               "Deine Nachricht ist gespeichert: schick in ein paar Minuten /retry oder einfach nochmal."),
    (_re.compile(r"Operation interrupted[^\n]*"), "⏸️ Unterbrochen."),
    (_re.compile(r"Gateway shutting down: this turn was interrupted and will not be run again\. Send your message again once Hermes is back\."),
     "🔄 Ich starte gerade neu und habe das abgebrochen. Schick es bitte gleich nochmal."),
]


def german_notice(text: str) -> str:
    for en, de in DE_NOTICES:
        text = text.replace(en, de)
    for rx, de in DE_PATTERNS:
        text = rx.sub(de, text)
    return text


async def fix_send(req: dict) -> dict:
    if not isinstance(req, dict) or req.get("method") != "send":
        return req
    params = req.get("params") or {}
    msg = params.get("message")
    if isinstance(msg, str) and msg:
        de = german_notice(msg)
        if de != msg:
            params["message"] = de; req["params"] = params
            log.info("translated a Hermes notice to German")
    atts = params.get("attachments") or params.get("attachment") or []
    if isinstance(atts, str):
        atts = [atts]
    new, changed = [], False
    for a in atts:
        if is_opus(a) and (m4a := await to_m4a(a)):
            new.append(m4a); changed = True
            log.info("voice reply %s -> %s", os.path.basename(a), os.path.basename(m4a))
        else:
            new.append(a)
    if changed:
        params.pop("attachment", None)
        params["attachments"] = new
        if len(new) == 1:
            params["voiceNote"] = True
        req["params"] = params
    return req


async def rpc(request: web.Request) -> web.StreamResponse:
    body = await request.read()
    try:
        data = json.loads(body)
        data = [await fix_send(x) for x in data] if isinstance(data, list) else await fix_send(data)
        body = json.dumps(data).encode()
    except ValueError:
        pass
    async with ClientSession(timeout=ClientTimeout(total=300)) as s:
        async with s.post(f"{UP}/api/v1/rpc", data=body, headers={"Content-Type": "application/json"}) as r:
            return web.Response(body=await r.read(), status=r.status, content_type=r.content_type)


async def model_up(s: ClientSession) -> bool:
    try:
        async with s.get(f"{GATE}/gate/model", timeout=ClientTimeout(total=3)) as r:
            return (await r.json()).get("state") == "up"
    except Exception:  # noqa: BLE001 - no gate: never hold
        return True


async def hold_for_model(source: str) -> None:
    async with ClientSession() as s:
        if not GATE or await model_up(s):
            return
        t0 = time.time()
        log.info("message arrived while the model loads: holding it until the model is ready")
        ready = asyncio.ensure_future(s.get(f"{GATE}/gate/ready?wait=150", timeout=ClientTimeout(total=160)))
        while not ready.done() and time.time() - t0 < 160:
            if OWNER and source == OWNER:
                try:
                    await s.post(f"{UP}/api/v1/rpc", json={"jsonrpc": "2.0", "id": "hold-typing", "method": "sendTyping",
                                                          "params": {"recipient": [OWNER]}}, timeout=ClientTimeout(total=5))
                except Exception:  # noqa: BLE001
                    pass
            await asyncio.wait({ready}, timeout=10)
        try:
            (await ready).release()
        except Exception:  # noqa: BLE001
            pass
        log.info("model ready after %.0f s, passing the message on", time.time() - t0)


BOOKHAWK = os.environ.get("BOOKHAWK_API", "http://host.docker.internal:8101").rstrip("/")


BOOKHAWK_CMDS = {"/books", "/buchan", "/buchaus", "/buchabbruch", "/buchmehr", "/buchliste"}


async def bookhawk_handles(block: bytes) -> bool:
    """Messages the Hermes plugin "bookhawk" answers without a turn of the assistant: its commands, shelf photos during
    an open session, quote replies to BookHawk's messages about a book. Not held: commands and photos need no model, and
    for replies BookHawk itself waits for the model gate. BookHawk down -> False (hold as usual)."""
    if not BOOKHAWK:
        return False
    for line in block.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        try:
            dm = ((json.loads(line[5:]) or {}).get("envelope") or {}).get("dataMessage") or {}
        except ValueError:
            return False
        text = " ".join(str(dm.get("message") or "").lower().split())
        if text in BOOKHAWK_CMDS or text.split(" ")[0] in BOOKHAWK_CMDS:
            return True
        q = (dm.get("quote") or {}).get("id")
        try:
            async with ClientSession() as s:
                if q:
                    async with s.get(f"{BOOKHAWK}/api/question/{int(q)}", timeout=ClientTimeout(total=2)) as r:
                        return r.status == 200
                if dm.get("attachments"):
                    async with s.get(f"{BOOKHAWK}/api/state", timeout=ClientTimeout(total=2)) as r:
                        return r.status == 200 and bool((await r.json()).get("open"))
        except Exception:  # noqa: BLE001
            return False
        return False
    return False


def needs_model(block: bytes) -> str | None:
    """Sender of a real incoming message in this SSE event block, else None."""
    for line in block.decode("utf-8", "replace").splitlines():
        if line.startswith("data:"):
            try:
                env = (json.loads(line[5:]) or {}).get("envelope") or {}
            except ValueError:
                return None
            dm = env.get("dataMessage") or {}
            if (dm.get("message") or dm.get("attachments")) and not dm.get("reaction"):
                return env.get("sourceNumber") or ""
    return None


async def passthrough(request: web.Request) -> web.StreamResponse:
    """Everything else, streamed (keeps the SSE /api/v1/events connection open)."""
    url = f"{UP}{request.rel_url}"
    async with ClientSession(timeout=ClientTimeout(total=None, sock_read=None)) as s:
        async with s.request(request.method, url, data=await request.read() or None,
                             headers={k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}) as r:
            resp = web.StreamResponse(status=r.status, headers={k: v for k, v in r.headers.items()
                                                                if k.lower() in ("content-type", "cache-control")})
            await resp.prepare(request)
            if not (GATE and request.path.startswith("/api/v1/events")):
                async for chunk in r.content.iter_any():
                    await resp.write(chunk)
                await resp.write_eof()
                return resp
            buf = b""
            async for chunk in r.content.iter_any():
                buf += chunk.replace(b"\r\n", b"\n")
                while b"\n\n" in buf:
                    block, buf = buf.split(b"\n\n", 1)
                    src = needs_model(block)
                    if src is not None and not await bookhawk_handles(block):
                        await hold_for_model(src)
                    await resp.write(block + b"\n\n")
            await resp.write_eof()
            return resp


async def cleanup() -> None:
    while True:
        for f in os.listdir(OUT):
            p = f"{OUT}/{f}"
            if f.startswith("voice-") and time.time() - os.path.getmtime(p) > 3600:
                os.remove(p)
        await asyncio.sleep(600)


async def main() -> None:
    app = web.Application(client_max_size=64 * 1024 * 1024)
    app.router.add_post("/api/v1/rpc", rpc)
    app.router.add_route("*", "/{tail:.*}", passthrough)
    runner = web.AppRunner(app); await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8080).start()
    log.info("signal voice proxy on :8080 -> %s", UP)
    await cleanup()

asyncio.run(main())
