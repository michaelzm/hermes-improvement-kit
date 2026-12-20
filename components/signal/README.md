# signal

> The assistant's own Signal number: a signal-cli daemon on the host for Hermes' Signal adapter, plus a small
> proxy that turns voice replies into voice notes iOS can play and rewrites Hermes' English failure notices into
> German.

## Why
- The owner talks to the agent over Signal only (Telegram was retired). Hermes' Signal adapter needs a
  signal-cli HTTP daemon; running it on the host (not inside the Hermes container) lets other host services
  (mail approvals, the approval service, claude-relay) use the same account and read the owner's reactions.
- Hermes hard-codes Ogg/Opus for Signal voice replies (`tools/tts_tool.py`, `OPUS_VOICE_PLATFORMS`). **Signal on
  iOS cannot play Ogg**; the proxy converts each Opus attachment to AAC `.m4a` (what Signal's own voice notes use)
  and sets `voiceNote: true`, so the reply arrives as a normal voice message.
- Hermes sends some notices in English no matter the display language ("This turn did not complete…", "Your
  request was not processed…", "…didn't respond in time on any of 3 attempts…", "Operation interrupted",
  "Gateway shutting down…"). The owner wants German only: the proxy replaces exactly those texts.
- signal-cli is built from the official native release with the GPG signature checked; old signal-cli versions
  are cut off by Signal after some months, so updating is a one-line change.

## Depends on
- Docker. A phone number that can receive one SMS (prepaid works) for the bot account.
- `hermes-core` uses it (`SIGNAL_HTTP_URL=http://host.docker.internal:8097`).
- Used directly on `:8096` by `mail`, `approvals-freigabe`, `claude-relay`.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `Dockerfile` | `~/signal/Dockerfile` | signal-cli native build, signature-verified, runs as uid 1000 |
| `compose.yaml` | `~/signal/compose.yaml` | `signal-cli` (:8096) + `voiceproxy` (:8097), both 127.0.0.1 + 172.17.0.1 |
| `voiceproxy/Dockerfile`, `voiceproxy/proxy.py` | `~/signal/voiceproxy/` | aiohttp + ffmpeg, ~7 KB of code |
| `signal.env.example` | `~/signal/.env` | `SIGNAL_ACCOUNT` |
| `secrets.env.example` | `~/signal/secrets.env` (chmod 600) | the registration-lock PIN, for re-registering |

## Install
1. Build signal-cli and prepare folders (the data folder holds the account keys — back it up, never share it):
   ```bash
   mkdir -p ~/signal/data ~/signal/outbox && cp -r components/signal/{Dockerfile,compose.yaml,voiceproxy} ~/signal/
   cp components/signal/signal.env.example ~/signal/.env      # set <BOT_SIGNAL_NUMBER>
   cd ~/signal && docker build -t signal-cli:0.14.11 .
   ```
2. Register the bot number (the owner does the captcha and reads the SMS code):
   ```bash
   SC="docker run --rm -it -v $HOME/signal/data:/data signal-cli:0.14.11 -a <BOT_SIGNAL_NUMBER>"
   # captcha: open https://signalcaptchas.org/registration/generate.html, solve it, copy the signalcaptcha:// link
   $SC register --captcha 'signalcaptcha://...'
   $SC verify <SMS-CODE>
   $SC setPin <PIN>                                   # registration lock; store it in ~/signal/secrets.env
   $SC updateProfile --given-name '<ASSISTANT_NAME>' --about 'Assistent'
   ```
3. Start: `cd ~/signal && docker compose up -d`.
4. Hermes side (`~/.hermes/.env`, see `components/hermes-core/hermes.env.example`):
   `SIGNAL_HTTP_URL=http://host.docker.internal:8097`, `SIGNAL_ACCOUNT=<BOT_SIGNAL_NUMBER>`,
   `SIGNAL_ALLOWED_USERS=<OWNER_SIGNAL_NUMBER>`, `SIGNAL_HOME_CHANNEL=<OWNER_SIGNAL_NUMBER>`,
   `SIGNAL_IGNORE_STORIES=true`; restart Hermes.

## Configuration
- Only the owner's number is allowed (`SIGNAL_ALLOWED_USERS`); everyone else is ignored by Hermes.
- signal-cli runs `--receive-mode on-start` (it receives continuously and streams events over SSE at
  `/api/v1/events`) and `--ignore-stories`.
- The containers mount `~/.hermes/cache` and `~/.hermes/workspace` read-only at the same paths Hermes uses
  (`/opt/data/...`), because Hermes passes attachment *paths* from its own container.
- German notices: `DE_NOTICES` (exact texts) and `DE_PATTERNS` (regexes) in `voiceproxy/proxy.py`. Add new
  English notices there after a Hermes upgrade.
- Update signal-cli: change `ARG VER` in the Dockerfile, `docker build -t signal-cli:<ver> .`, change the image
  tag in `compose.yaml`, `docker compose up -d`.

## Verify
```bash
curl -s -o /dev/null -w '%{http_code}\n' localhost:8096/api/v1/check   # 200: signal-cli daemon up
curl -s -o /dev/null -w '%{http_code}\n' localhost:8097/api/v1/check   # 200: proxy up and passing through
curl -s -X POST localhost:8096/api/v1/rpc -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","method":"version","id":1}'             # {"result":{"version":"0.14.11"}...}
docker logs hermes 2>&1 | grep "signal connected"
docker logs signal-voiceproxy 2>&1 | tail -3                   # "voice reply ... -> voice-xxxx.m4a" after a voice answer
```
On the phone: send the bot a voice note; the reply must be a voice message that plays on iOS.

## Rollback
- Without the proxy: point Hermes at signal-cli directly (`SIGNAL_HTTP_URL=http://host.docker.internal:8096`);
  voice replies then only play on Android/desktop and notices stay English.
- `docker compose down` in `~/signal` stops both; the account stays in `~/signal/data`.

## Gotchas
- **Ports have no authentication.** Anyone who can reach :8096/:8097 can send as the bot. Bind only to
  127.0.0.1 and the Docker bridge (172.17.0.1), never to the LAN.
- **Keep signal-cli current**: Signal stops accepting old clients after some months (symptom: sends fail,
  "outdated client" in the log).
- **The data folder is the identity**: losing `~/signal/data` means re-registering (and the registration-lock PIN
  is needed within the lock period). It must be in the backup.
- **iOS cannot play Ogg/Opus** — without the proxy, voice replies arrive as an unplayable file on iPhones.
- **Signal cannot delete the owner's messages**: commands that carry secrets (`/vault_add` in components/browser)
  must tell the owner to delete the message themselves.
- **Reactions and quoted replies to approval cards** ("🔐 Freigabe") belong to the approval service; Hermes-side
  plugins skip them so the agent never sees or answers them.
- Signal's standard photo quality is 1152×2048; for documents tell the owner to set Signal → Settings → Data and
  storage → Media quality → High.
