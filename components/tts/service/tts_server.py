"""Local text-to-speech for Hermes: KittenTTS 2 mini, one German voice, OpenAI-compatible endpoint.

POST /v1/audio/speech  {"input": "...", "voice": "iris", "response_format": "opus|mp3|wav|flac", "speed": 1.0}
(Authorization: Bearer $TTS_TOKEN). The model stays loaded; nothing leaves the machine.
"""
import hmac, io, json, logging, os, subprocess, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import soundfile as sf
from kittenml import KittenTTS

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tts")
TOKEN = os.environ["TTS_TOKEN"]  # privacy-ok: read from the environment, no value here
VOICE = os.environ.get("TTS_VOICE", "iris")
LANG = os.environ.get("TTS_LANGUAGE", "de")
MODEL = KittenTTS(os.environ["MODEL_DIR"])
MODEL.generate("Bereit.", voice=VOICE, language=LANG)  # warm-up: the first call is slow
LOCK = threading.Lock()  # one synthesis at a time keeps CPU and RAM predictable
FORMATS = {"opus": ("ogg", ["-c:a", "libopus", "-b:a", "32k"], "audio/ogg"),
           "mp3": ("mp3", ["-c:a", "libmp3lame", "-b:a", "64k"], "audio/mpeg"),
           "flac": ("flac", [], "audio/flac"), "wav": ("wav", [], "audio/wav")}


def synth(text: str, fmt: str, speed: float) -> tuple[bytes, str]:
    with LOCK:
        audio = MODEL.generate(text, voice=VOICE, language=LANG, speed=speed)
    wav = io.BytesIO(); sf.write(wav, audio, 24000, format="WAV")
    ext, args, ctype = FORMATS.get(fmt, FORMATS["mp3"])
    if ext == "wav":
        return wav.getvalue(), ctype
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "wav", "-i", "pipe:0", *args, "-f", ext, "pipe:1"],
                         input=wav.getvalue(), capture_output=True, check=True)
    return out.stdout, ctype


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True, "voice": VOICE, "language": LANG})
        if self.path == "/v1/models":
            return self._send(200, {"data": [{"id": "kitten-tts-2-mini", "object": "model"}]})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/v1/audio/speech":
            return self._send(404, {"error": "not found"})
        if not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {TOKEN}"):
            return self._send(401, {"error": "unauthorized"})
        try:
            p = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 200_000)) or b"{}")
            text = str(p.get("input") or "").strip()
            if not text:
                return self._send(400, {"error": "input missing"})
            t = time.time()
            audio, ctype = synth(text, str(p.get("response_format") or "mp3"), float(p.get("speed") or 1.0))
            log.info("%d chars -> %s %d bytes in %.2fs", len(text), p.get("response_format"), len(audio), time.time() - t)
            self._send(200, audio, ctype)
        except Exception as e:  # noqa: BLE001
            log.warning("synthesis failed: %s", type(e).__name__)
            self._send(500, {"error": f"{type(e).__name__}: {str(e)[:200]}"})


if __name__ == "__main__":
    log.info("KittenTTS 2 mini ready: voice %s (%s) on :%s", VOICE, LANG, os.environ.get("PORT", "8094"))
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8094"))), Handler).serve_forever()
