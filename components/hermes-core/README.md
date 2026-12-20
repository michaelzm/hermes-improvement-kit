# hermes-core

> Hermes Agent in Docker with the config changes that matter for a local Qwen4 + Signal setup: working
> reasoning, a quiet German chat, local speech in and out, daily session resets, and a behaviour-rules template.

## Why
Hermes' defaults assume a cloud model and an English CLI user. With a local Qwen4 on Signal they caused real
problems, each fixed by one setting:
- `agent.reasoning_effort: medium` (default) is rejected by Qwen4 (accepts off/low/high/xhigh) → `high`.
- `auxiliary.voice_chat.reasoning_effort: none` (default) answered **every voice note without thinking**; voice
  requests were badly misunderstood (an email draft asked a shop to "buy 4 new rims" when the owner wanted 4 of
  their own rims fitted) → `''` (inherit the session effort).
- English system notices, progress lines and restart pings in the owner's German chat → the quiet-chat block
  (`display.*`, `platforms.*.gateway_restart_notification`) plus German rewrites in the Signal voice proxy.
- `busy_input_mode: interrupt` dropped a Home Assistant event turn ("Your request was not processed") →
  `steer`.
- One endless session grew for days → community plugin `hermes-session-reset-policy` (idle 6 h or daily at
  04:00, carries the last 6 turns over). Nothing is lost: Hindsight retains every turn.
- Whisper `small` misheard key words ("auswählen" → "auswellen") → `turbo` (large-v3-turbo on the CPU, ~6 s per
  30 s voice note) plus `initial_prompt` with names and terms the owner uses.

## Depends on
- `inference-ninfer` (model at `host.docker.internal:8000`, id `qwen4`, 262,144-token window; Hermes refuses
  windows below 64k).
- `signal` (signal-cli + voice proxy on the host).
- Optional components plug in through `hermes.env.example` and `plugins.enabled` (memory-hindsight, tts, mail,
  approvals-freigabe, browser, archive-paperless, home-assistant, claude-relay).
- Docker, ~4 GB RAM for the container.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `compose.yaml` | `~/hermes/compose.yaml` | image `nousresearch/hermes-agent:stable`, data volume `~/.hermes:/opt/data` |
| `hermes.env.example` | `~/.hermes/.env` (chmod 600) | all env names Hermes uses, with the providing component |
| `config-overlay.yaml` | merged into `~/.hermes/config.yaml` | only the keys this setup changes, each commented |
| `merge-config.py` | `~/.hermes/merge-config.py` | comment-preserving deep merge (ruamel.yaml from the Hermes venv) |
| `soul-rules.md` | rules into `~/.hermes/SOUL.md` | behaviour rules template, no personal facts |
| `cron/qwen4_watch.py` | `~/.hermes/scripts/qwen4_watch.py` | "Modell-Wächter": tells the owner when the model watchdog restarted Qwen4 |
| `upgrade-checklist.md` | — | what to check after `docker compose pull` |
| `../memory-hindsight/qwen-pick-hook.sh` | `~/hermes/qwen-pick-hook.sh` | mounted as `/etc/cont-init.d/60-qwen-pick` by `compose.yaml` |

## Install
1. Replace placeholders: `grep -rnoE '<[A-Z][A-Z0-9_]+>' components/hermes-core`.
2. Folders and env:
   ```bash
   mkdir -p ~/hermes ~/.hermes && cp components/hermes-core/compose.yaml ~/hermes/
   cp components/memory-hindsight/qwen-pick-hook.sh ~/hermes/ && chmod +x ~/hermes/qwen-pick-hook.sh   # or remove its mount line
   cp components/hermes-core/hermes.env.example ~/.hermes/.env && chmod 600 ~/.hermes/.env               # fill in
   ```
3. First start (creates the default `config.yaml`): `cd ~/hermes && docker compose up -d`, wait for the log
   line `✓ signal connected` (or the platform you configured).
4. Merge the config changes and restart:
   ```bash
   cp components/hermes-core/config-overlay.yaml components/hermes-core/merge-config.py ~/.hermes/
   docker exec -u hermes hermes /opt/hermes/.venv/bin/python /opt/data/merge-config.py /opt/data/config-overlay.yaml
   cd ~/hermes && docker compose restart
   ```
   `plugins.enabled` in the overlay **replaces** the list: keep only plugins you actually installed.
5. Local speech-to-text packages (Whisper on the CPU, no Piper):
   `docker exec -u hermes hermes hermes pm install --extra stt-whisper --without piper`, restart.
   The model (~1.6 GB) downloads on first use into `~/.hermes/.cache/huggingface`.
6. Session reset plugin (community, code reviewed: stdlib only, no network or file access), pinned:
   ```bash
   docker exec -u hermes hermes hermes plugins install https://github.com/fastfinge/hermes-session-reset-policy.git \
     --ref 45b94a09f553c4b647036ff844edb10217fc4f99 --yes-deps --enable
   ```
   Its settings are the `session_reset:` block of the overlay (`notify: false` because its notice is English).
7. Persona and rules: write `~/.hermes/SOUL.md` from `soul-rules.md`.
8. Cron watcher for the model (needs the watchdog from `inference-ninfer`):
   ```bash
   mkdir -p ~/.hermes/scripts && cp components/hermes-core/cron/qwen4_watch.py ~/.hermes/scripts/
   docker exec -u hermes hermes hermes cron create "every 10m" --name "Modell-Wächter" \
     --script qwen4_watch.py --no-agent --deliver signal --no-wrap-response
   ```

## Configuration
- Everything worth changing is commented in `config-overlay.yaml`. Settings are changed later with
  `docker exec -u hermes hermes hermes config set <key> <value>` + `docker compose restart`.
- Secrets (names only, in `~/.hermes/.env`): `HERMES_MODEL_API_KEY`, `AUXILIARY_VISION_API_KEY` (any string for
  the local server), `VOICE_TOOLS_OPENAI_KEY` (= `TTS_TOKEN` of components/tts), `MAIL_TOKEN`, `FREIGABE_TOKEN`,
  `PAPERLESS_TOKEN`, `HASS_TOKEN`, `API_SERVER_KEY`. Each must match the value in the providing service's `.env`.
- Never put `HINDSIGHT_API_KEY` into `~/.hermes/.env`: the Hindsight plugin reads it as a **cloud** key and
  switches to cloud mode. Its key lives in `~/.hermes/hindsight/config.json` (components/memory-hindsight).
- Cron jobs used in this setup (all `no_agent`, deliver `signal`, scripts in `~/.hermes/scripts/`):

  | Job | Schedule | Script | Component |
  |---|---|---|---|
  | Modell-Wächter | every 10 min | `qwen4_watch.py` | hermes-core (watchdog in inference-ninfer) |
  | Heizungs-Wächter | every 5 min | `heating_watch.py` | home-assistant |
  | Backup-Wächter | daily 09:30 | `backup_watch.py` | backup |

  `--no-agent` jobs run the script and send its stdout as-is (nothing printed = nothing sent), so they cost no
  model time.

## Verify
```bash
docker exec -u hermes hermes hermes --version
docker exec -u hermes hermes hermes config get agent.reasoning_effort                 # high
docker exec -u hermes hermes hermes config get auxiliary.voice_chat.reasoning_effort  # (empty)
docker exec -u hermes hermes hermes plugins list                                      # your plugins enabled
docker logs hermes 2>&1 | grep -E "signal connected|ERROR" | tail -3
```
Then on Signal: a text message gets a German answer without tool-progress lines; a voice note gets a playable
voice reply. Full list after upgrades: `upgrade-checklist.md`.

## Rollback
- Config: `merge-config.py` writes `config.yaml.bak-<unix time>` before every merge; copy it back and restart.
- Session reset: `hermes plugins disable hermes-session-reset-policy` (or remove the `session_reset:` block).
- Quiet chat: delete the `display.platforms.signal` block; defaults come back after a restart.
- Whole component: `cd ~/hermes && docker compose down` (data in `~/.hermes` stays).

## Gotchas
- **Do not add `init: true` or `user:`** to the compose service: the image runs s6-overlay as PID 1 and drops to
  `HERMES_UID` itself; either change breaks startup.
- **A session keeps its SOUL.md and notes snapshot until `/new`** (or the session reset). After editing SOUL.md,
  USER.md or MEMORY.md tell the owner to send `/new`.
- **Hermes resends old reasoning with every request.** If the model's chat template keeps it
  (`preserve_thinking` true), thinking piles up turn after turn until a "runaway repetition loop" cut. The fix is
  server-side (components/inference-ninfer, chat-template fix), not a Hermes setting.
- **`hermes config set` warns "not a recognized key"** for `tts.openai.base_url`; it is read anyway.
- **Hermes' validator calls `agent.reasoning_effort` unknown**; it works.
- **Plugin toolsets are per platform**: a plugin tool is invisible to the agent until its toolset is in
  `platform_toolsets.<platform>`.
- **Plugin commands are not listed by Hermes' `/help`**; components/browser's `vault_chat` adds its own section.
- **Files reach Signal only from `/opt/data/cache/`** (`MEDIA:<path>`); anything else is dropped silently.
- **`hermes -z "..."` test turns are retained into Hindsight** as if the owner had said them; delete the test
  document afterwards (components/memory-hindsight).
- **Hermes' built-in `/approve` gate is in-process only**: the agent holds a terminal and tokens in the same
  container, so real approval boundaries must be host-side (components/approvals-freigabe).
- **The model-server swap changes the window**: with HyperQwen (131,072) set `model.context_length` accordingly;
  `inference-ninfer/use-hyperqwen` does it.
- **Hermes logs "model.context_length pins qwen4 at 262,144 but the provider advertises 131,072"**: a stale
  provider cache from the old server; the pin wins and matches the real window. Harmless.
