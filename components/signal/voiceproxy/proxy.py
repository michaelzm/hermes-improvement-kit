"""Signal voice proxy: sits between Hermes and the signal-cli HTTP daemon.

Hermes sends TTS voice replies to Signal as Ogg/Opus, which Signal on iOS cannot play. For every JSON-RPC "send"
whose attachments include Ogg/Opus audio, this converts the audio to AAC (.m4a, what Signal's own voice notes use)
into /outbox (shared with signal-cli) and sets voiceNote=true, so it arrives as a normal voice message.
Everything else (other RPC calls, the SSE event stream) is passed through unchanged.
"""
import asyncio, json, logging, os, time, uuid
from aiohttp import web, ClientSession, ClientTimeout

UP = os.environ.get("UPSTREAM", "http://signal-cli:8080").rstrip("/")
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


async def passthrough(request: web.Request) -> web.StreamResponse:
    """Everything else, streamed (keeps the SSE /api/v1/events connection open)."""
    url = f"{UP}{request.rel_url}"
    async with ClientSession(timeout=ClientTimeout(total=None, sock_read=None)) as s:
        async with s.request(request.method, url, data=await request.read() or None,
                             headers={k: v for k, v in request.headers.items() if k.lower() not in ("host", "content-length")}) as r:
            resp = web.StreamResponse(status=r.status, headers={k: v for k, v in r.headers.items()
                                                                if k.lower() in ("content-type", "cache-control")})
            await resp.prepare(request)
            async for chunk in r.content.iter_any():
                await resp.write(chunk)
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
