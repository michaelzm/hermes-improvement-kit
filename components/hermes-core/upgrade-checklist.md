# Hermes upgrade checklist

The image (`nousresearch/hermes-agent:stable`) holds no data; everything lives in `~/.hermes` (mounted at
`/opt/data`). Upgrades are `pull + up -d`, then these checks, because several local changes sit in places an
upgrade can reset.

## Upgrade

```bash
docker exec -u hermes hermes hermes backup --quick      # snapshot config, state.db, .env, cron
cd ~/hermes && docker compose pull && docker compose up -d
docker logs -f hermes                                   # wait for "✓ signal connected"
```
Never run `docker compose down -v` in `~/hindsight`: `-v` deletes the memory volume.

## Checks

```bash
H="docker exec -u hermes hermes hermes"
$H --version
$H plugins list                                       # own plugins enabled (see config-overlay.yaml)
$H memory status                                      # hindsight available
$H config get tts.provider                            # openai (pointing at the local TTS service)
$H config get auxiliary.voice_chat.reasoning_effort   # must be EMPTY, not none
$H config get agent.reasoning_effort                  # high
curl -s localhost:8094/health                         # local TTS answers
grep qwen_pick ~/.hermes/logs/agent.log | tail -2     # after the first message: "installed" and "picked, N of 50"
docker logs hermes 2>&1 | grep -i -E "error|disabled" | tail
```

- Send a short voice note on Signal: expect a reply as a **playable** voice message (iOS needs the voice proxy's
  .m4a conversion, components/signal).
- If voice replies break: check that `tts.openai.base_url` survived (without it Hermes would call the real OpenAI
  and fail, the key is only the local token).
- If plugin dependencies are reported missing: `docker exec -u hermes hermes hermes pm install`, restart.
  Test pm-installed deps with the python in `~/.hermes/installs/*/environments/*/venv`, not `/opt/hermes/.venv`.
- Hermes' hard-coded English failure notices: the voice proxy translates the known ones; new wording in an
  upgrade passes through in English — add it to `DE_NOTICES`/`DE_PATTERNS` in components/signal/voiceproxy/proxy.py.
- A `hermes -z "..."` test turn is retained into Hindsight: delete its document afterwards
  (components/memory-hindsight, "Gotchas"). Never DELETE `.../memories` (wipes the whole bank).
