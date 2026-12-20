# tts

> Local German text-to-speech for Hermes' voice replies: KittenTTS 2 mini on the CPU behind an
> OpenAI-compatible `/v1/audio/speech` endpoint. Nothing leaves the machine.

## Why
Hermes' built-in `kittentts` provider is KittenTTS v1 (English only). KittenTTS 2 speaks German, is small
(82M parameters, int8 ONNX) and fast on the CPU (~2 s per 10 s of speech), but its first call after loading
takes ~9 s, so it runs as a service that loads once and warms up at start. Hermes talks to it through its
generic `openai` TTS provider, which is also a native-Opus provider (voice bubbles work without conversion,
except on Signal for iOS: see `components/signal`).

Only one voice is kept: the int8 model, `vocab.json`, a trimmed `config.json` and a voice pack with just that
voice (80 MB on disk instead of ~400 MB). Voice `iris` was chosen by ear after comparing many presets and other
models (Piper, Supertonic, Zonos, Kokoro and others were tried and removed). Preset voices only, no cloning.

## Depends on
- `host` (Docker). CPU only: 4 cores, limit 1.5 GB RAM (~270 MB idle, ~0.6 GB while speaking).
- `hermes-core` for the Hermes settings; `signal` for iOS-playable voice notes on Signal.
- Speech-to-text is not here: Hermes runs Whisper `turbo` locally on the CPU (`components/hermes-core`).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `compose.yaml` | `$HOME/tts/compose.yaml` | container `tts`, image `tts-kitten:latest` (built locally), offline at runtime |
| `.env.example` | `$HOME/tts/.env` (chmod 600) | `TTS_TOKEN` |
| `service/Dockerfile` | `$HOME/tts/service/` | python:3.12-slim + ffmpeg + CPU torch + `kittenml` |
| `service/tts_server.py` | `$HOME/tts/service/` | HTTP server: loads once, warms up, one synthesis at a time, ffmpeg for opus/mp3/flac |
| `service/prepare_model.py` | `$HOME/tts/service/` | one-off: download and trim to one language + one voice |

## Install
```bash
# from this folder (components/tts)
mkdir -p ~/tts/models && cp -r compose.yaml service .env.example ~/tts/ && cd ~/tts
cp .env.example .env && chmod 600 .env
sed -i "s/^TTS_TOKEN=.*/TTS_TOKEN=$(openssl rand -hex 32)/" .env
docker compose build
docker run --rm -v ~/tts/models:/models tts-kitten:latest python -I /app/prepare_model.py de iris   # needs internet once
docker compose up -d && sleep 20 && curl -s localhost:8094/health
```
Hermes side (`components/hermes-core`):
```bash
H="docker exec -u hermes hermes hermes"
$H config set tts.provider openai
$H config set tts.openai.base_url http://host.docker.internal:8094/v1
$H config set tts.openai.model kitten-tts-2-mini
$H config set tts.openai.voice iris
# ~/.hermes/.env: VOICE_TOOLS_OPENAI_KEY=<the same value as TTS_TOKEN>   (the owner/agent edits the file; never print it)
cd ~/hermes && docker compose restart
```

## Configuration
- Voice/language are fixed by the service (`TTS_VOICE`, `TTS_LANGUAGE`), whatever the request says.
- Other German-capable voices of the model: `lena`, `greta`, `jonas`, `felix` (native German) and `eleanor`,
  `martha`, `serena`, `iris`, `grace`, `edith`, `diana`, `otis`, `vincent` (English characters that also speak
  German). Switch (replaces the voice on disk):
  ```bash
  cd ~/tts && rm -rf models/kitten-tts-2-mini
  docker run --rm -v ~/tts/models:/models tts-kitten:latest python -I /app/prepare_model.py de greta
  sed -i 's/TTS_VOICE: iris/TTS_VOICE: greta/' compose.yaml && docker compose up -d
  docker exec -u hermes hermes hermes config set tts.openai.voice greta
  ```
- New token: new `TTS_TOKEN` in `~/tts/.env`, same value as `VOICE_TOOLS_OPENAI_KEY` in `~/.hermes/.env`, then
  `docker compose up -d` here and restart Hermes.
- API: `POST /v1/audio/speech` with `Authorization: Bearer $TTS_TOKEN`, JSON
  `{"input": "...", "response_format": "opus|mp3|wav|flac", "speed": 1.0}`; `GET /health` and `/v1/models` need no token.

## Verify
```bash
curl -s localhost:8094/health          # {"ok": true, "voice": "iris", "language": "de"}
set -a; . ~/tts/.env; set +a
curl -s -o /tmp/tts-test.mp3 -w '%{http_code} %{size_download} bytes\n' localhost:8094/v1/audio/speech \
  -H "Authorization: Bearer $TTS_TOKEN" -H 'Content-Type: application/json' \
  -d '{"input":"Hallo, das ist ein Test der Sprachausgabe.","response_format":"mp3"}'
unset TTS_TOKEN                         # expect: 200 and a few tens of KB; play /tmp/tts-test.mp3
docker logs tts --tail 3                # one line per reply: chars, format, bytes, seconds
```
End to end: send the agent a voice note on Signal; the reply comes back as a voice message.

## Rollback
- Hermes without voice output: `hermes config set tts.provider none` (or remove the `tts.*` keys), restart Hermes.
- Stop the service: `docker compose stop` in `~/tts`.

## Gotchas
- **Keep it loaded**: the first synthesis after a model load takes ~9 s; the server warms up at start, so only
  restarts pay that.
- **One synthesis at a time** (a lock) keeps CPU and RAM predictable; parallel requests queue.
- **`HF_HUB_OFFLINE=1` at runtime**: run `prepare_model.py` (online) before the first start, or the server
  cannot find the model.
- **Signal on iOS cannot play Ogg/Opus**, which Hermes hard-codes for Signal voice notes; the voice proxy in
  `components/signal` converts to AAC `.m4a`.
- **`./models` must be writable by uid 1000** for `prepare_model.py` (the image runs as 1000:1000).
