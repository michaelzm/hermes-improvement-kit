# Architecture

Everything runs on one Linux box with one 24 GB GPU. Hermes (the agent) is the only component the owner
talks to; everything else is a small local service with one job. Each service binds to `127.0.0.1` and to
the Docker bridge gateway `172.17.0.1`, so the Hermes container reaches it as `host.docker.internal:<port>`
and nothing is exposed to the LAN unless a README says so.

```
 Owner's phone (Signal)
        │
        ▼
 signal-cli :8096 ──► voiceproxy :8097 ◄──────────────┐   voice as .m4a for iOS, German notices
        │  (SSE events: messages, 👍/👎 reactions)      │
        │                                              │
        ├──► claude-relay (optional, host)             │
        ├──► freigabe :8098  approvals (host-side)      │
        ├──► mail :8093      IMAP/SMTP, draft → approve │
        ▼                                              │
 ┌──────────────────────── Hermes container ───────────┴───────────────────────────┐
 │ gateway (Signal platform) · plugins: hindsight(+qwen_pick) archiv paperless      │
 │ freigabe mail vault_chat ha_admin homeassistant claude_relay session-reset       │
 │ skills: email-drafting, home-assistant handbook, shopping template · cron        │
 │ STT: local Whisper turbo (CPU, inside the container)                             │
 └──┬──────────┬────────────┬──────────┬────────────┬──────────┬──────────┬────────┘
    │          │            │          │            │          │          │
    ▼          ▼            ▼          ▼            ▼          ▼          ▼
 Qwen4      Hindsight    TTS :8094  Paperless   Home Assist. browser   SearXNG
 ninfer-all  :8893        KittenTTS  :8095       :8123 (host  CDP :9223 :8888
 :8000 (GPU) │  └► Postgres (CPU)    ▲          network)     viewer
    ▲        ▼                       │                       :3001
    │     embed :8091                archivki (PaddleOCR CPU
    │     harrier-0.6b (CPU) ◄────── + Qwen4 validator)
    └──── Qwen4 is used by Hermes, Hindsight (fact extraction), archivki, the archive splitter
```

## Ports

| Port | Service | Component | Bound to |
|---|---|---|---|
| 8000 | Model gate (sleep controller): OpenAI API for Qwen4, model id `qwen4`; starts the model on demand | sleep | 127.0.0.1, 172.17.0.1 |
| 8010 | Qwen4 itself (ninfer-all), only the gate talks to it | inference-ninfer | 127.0.0.1 |
| 8091 | Embeddings (llama.cpp, harrier-oss-v1-0.6b) | embeddings | 127.0.0.1, 172.17.0.1 |
| 8093 | Mail service | mail | 127.0.0.1, 172.17.0.1 |
| 8094 | TTS (KittenTTS 2, OpenAI `/v1/audio/speech`) | tts | 127.0.0.1, 172.17.0.1 |
| 8095 | Paperless-ngx web UI | archive-paperless | LAN (login) |
| 8096 | signal-cli HTTP daemon (JSON-RPC + SSE) | signal | 127.0.0.1, 172.17.0.1 |
| 8097 | Signal voice proxy (Hermes' `SIGNAL_HTTP_URL`) | signal | 127.0.0.1, 172.17.0.1 |
| 8098 | Freigabe (approval service) | approvals-freigabe | 127.0.0.1, 172.17.0.1 |
| 8099 | Claude relay status (read-only) | claude-relay | 127.0.0.1, 172.17.0.1 |
| 8100 | BookHawk web UI (read-only) | bookhawk | LAN (no login: home network only) |
| 8101 | BookHawk API (sessions, photos, search) | bookhawk | 127.0.0.1, 172.17.0.1 |
| 8102 | Web evidence (search and page reader for Hermes) | web-evidence | 127.0.0.1, 172.17.0.1 |
| 8123 | Home Assistant (host network) | home-assistant | LAN |
| 8888 | SearXNG (Hermes web search) | host | 127.0.0.1, 172.17.0.1 |
| 8893 | Hindsight API | memory-hindsight | 127.0.0.1, 172.17.0.1 |
| 9999 | Hindsight web UI | memory-hindsight | LAN (login), optional |
| 3001 | Shared browser viewer (HTTPS) | browser | 127.0.0.1 (use `ssh -L`) |
| 9223 | Shared browser CDP (for Hermes only) | browser | 172.17.0.1 |

## Trust boundaries

The agent holds tokens and a terminal inside its container, so in-process checks are not a security
boundary. Every action with real-world consequences is gated **outside** the Hermes container:

- **Sending mail**: Hermes can only create drafts. The mail service sends only after the owner reacts 👍
  on a Signal card. The decision token never enters Hermes (component `mail` + `approvals-freigabe`).
- **Ordering / browser checkout**: checkout URLs are blocked by a Chromium managed policy. Freigabe unlocks
  them for 20 minutes only after the owner's 👍 (component `browser` + `approvals-freigabe`).
- **Approvals are read from signal-cli's event stream** and authenticated by Signal (sender = owner's
  number). The model cannot forge a reaction.
- **Archive**: Hermes' Paperless user can view and add documents, never change or delete them.
- **Home Assistant**: entity allowlist/denylist; the plug that powers the server itself is denylisted.
- **Memory**: Hindsight runs local-only; the plugin's cloud endpoints are blackholed in the Hermes
  container (`extra_hosts`).
- **Web pages are hostile input**: the page reader (`web-evidence`) contacts public addresses only, runs no scripts and has no
  access to Hermes' data. Search words go to the engines SearXNG asks and to Exa and Parallel; the question itself stays local.
- **No bot-check bypass**: the owner solves CAPTCHAs and logs in through the browser viewer.

## Data that matters (back it up)

`~/.hermes` (agent state, memories, skills, cron, state.db), the Hindsight Postgres volume, Paperless
(media + database), Home Assistant config, signal-cli data (the bot's Signal identity), every `.env` /
`secrets.env`. See `components/backup` and `docs/restore.md`.
