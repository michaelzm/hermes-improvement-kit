# Sleep controller

> Suspends the box when nothing is going on, wakes it on a timer to read Signal and before anything scheduled, and
> loads the model only when something needs it.

## Why
A single-owner assistant is idle almost all day. Measured on the reference machine over 20 h: model requests only
during conversations and cron jobs. Awake the box draws several tens of watts (the GPU alone ~14 W with the model loaded);
S3 suspend draws a few. Signal keeps messages on its server while the box sleeps, so a timer wake every few minutes is
enough to answer, with a delay of at most one poll interval plus ~45 s model start.

Decisions:
- **Poll, don't push.** Nothing on the LAN can see a Signal message arrive, so wake-ups are timer-based: 5 min
  07:00-23:00, 30 min at night. Wake-on-LAN is set before every suspend as a manual way in.
- **Unload the model before every suspend.** With `NVreg_PreserveVideoMemoryAllocations=1` (Ubuntu default) the driver
  copies all used VRAM (~24 GB) to `/var/tmp` on each suspend.
- **Model gate on :8000** instead of changing every client: Hermes, Hindsight, Paperless and archivki keep their URL; the
  gate starts the container and holds the request (~45 s from a SATA SSD).
- **One user service + a tiny root helper** (`sudo` rule for exactly one script) instead of a root daemon.

## Depends on
`inference-ninfer` (container `ninfer-qwen4`, moved to `127.0.0.1:8010`), `signal` (signal-cli SSE on :8096, voiceproxy),
`hermes-core`. Optional: `home-assistant` (time triggers, re-arm, Matter guard), `claude-relay` (busy status).
Host: working S3 (`cat /sys/power/mem_sleep` shows `[deep]`), RTC wake, `rtcwake`, `ethtool`, `nsenter`, `ss`.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/sleep/sleepd.py` | `~/sleep/` | the controller (stdlib only); defaults at the top |
| `host/sleep/config.json` | `~/sleep/` | settings over the defaults; ships with `"enabled": false` (dry run) |
| `host/sleep/sleepctl` | `~/sleep/` | `sleepctl` status · `stay 90` · `off`/`on` · `test 90` · `history` · `log` |
| `host/sleep/hermes-sleep` | `/usr/local/sbin/` via `install.sh` | root helper: `suspend <epoch>`, `kick-signal` |
| `host/sleep/install.sh` | run once with sudo | installs the helper + `/etc/sudoers.d/hermes-sleep` |
| `host/sleep/hermes-sleepd.service` | `~/.config/systemd/user/` (symlink) | user service, needs linger |
| `hermes/plugins/schlaf/` | `~/.hermes/plugins/schlaf/` | agent tool `wachplan` (toolset `schlaf`) |

Changes in other components (already in this kit): `inference-ninfer/compose.yaml` (port 8010), `use-ninfer`,
`use-hyperqwen`, `watchdog/qwen4-watchdog.sh` (probes :8010, respects the gate), `signal/voiceproxy/proxy.py` +
`signal/compose.yaml` (hold messages while the model loads), `memory-hindsight/qwen_pick.py` (cold-model shortcut),
`hermes-core/config-overlay.yaml` (plugin + toolset).

## Install
1. Check suspend + RTC wake once by hand: `sudo rtcwake -m no -s 60 && sudo systemctl suspend` (back after ~60 s).
2. `mkdir -p ~/sleep && cp components/sleep/host/sleep/* ~/sleep/ && chmod +x ~/sleep/sleepctl ~/sleep/sleepd.py`
3. `sudo sh ~/sleep/install.sh`
4. Move ninfer to :8010 (this kit's `inference-ninfer/compose.yaml` already does) and recreate it:
   `cd ~/ninfer-all && docker compose up -d ninfer`
5. `ln -sf ~/sleep/hermes-sleepd.service ~/.config/systemd/user/ && systemctl --user daemon-reload && systemctl --user enable --now hermes-sleepd`
6. Copy `hermes/plugins/schlaf` to `~/.hermes/plugins/`, merge the hermes-core overlay (plugin `schlaf` + toolset), add
   `SIGNAL_OWNER` to `~/signal/.env`, `docker compose up -d --build voiceproxy` in `~/signal`, restart Hermes.
7. Watch the dry run for a day (`sleepctl`, `sleepctl log`), then set `"enabled": true` in `config.json` and
   `systemctl --user restart hermes-sleepd`.

## Configuration
`~/sleep/config.json`: `enabled`, `day_start`/`day_end`, `poll_day_min`/`poll_night_min`, `idle_day_min`/`idle_night_min`
(stay awake after the last activity), `model_idle_unload_min`. Others (defaults in `sleepd.py`): `min_awake_s` (45),
`wake_lead_s` (120), `event_hold_s` (240), `cron_min_interval_min` (60: shorter interval jobs = watchdogs don't wake),
`ssh_idle_min` (20), `cpu_total_pct`/`cpu_proc_pct`, `busy_units_user`/`busy_units_system`, `climates` + `matter_guard`.
HA access reads `HASS_TOKEN` from `~/homeassistant/secrets.env`.

**Stays awake while**: a model request runs or ran within the idle time · a Signal message or the owner typing within the
idle time · 45 s after a timer wake (queued messages) · 15 min after a WoL/power-button wake · 10 min after boot · 2 min
before to 4 min after a scheduled event · an SSH terminal had input or output in the last 20 min (scp/sftp always) ·
GDM runs · a Claude relay run · listed systemd units run · a `block` sleep inhibitor · CPU above the thresholds ·
`sleepctl stay/off` · the agent's `wachplan wach_bleiben` · an **app hold**: any `~/sleep/holds/*.json` with
`{"until": <unix ts>, "why": "..."}` in the future (capped at 12 h; local services such as `bookhawk` write one
while they work and delete it when done).

**Wakes for**: the poll interval · Hermes cron jobs (`~/.hermes/cron/jobs.json`, except interval jobs under 60 min) ·
time and sun triggers of enabled HA automations (read through the HA API, so automations the agent creates count) · the
agent's one-off `wecken` entries (`~/.hermes/sleep/requests.json`, validated: ≤ 14 days ahead, stay awake ≤ 12 h).

## Verify
```bash
sleepctl                      # "auto-sleep: ON", reasons, upcoming wakes, model state
curl -s localhost:8000/gate/model                                # {"state": "up"|"down", ...}
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen4","max_tokens":5,"messages":[{"role":"user","content":"hi"}]}'   # starts the model if down
sleepctl test 90              # suspends now for 90 s; then: sleepctl history, sleepctl log
```
After a wake the log shows `woke after … min`, `HA automations re-armed`; `docker logs signal-cli` shows
`Connection closed unexpectedly, reconnecting in 100 ms` (the kick).

## Rollback
`sleepctl off` keeps the box awake (the model stays on demand). Fully: `systemctl --user disable --now hermes-sleepd`,
publish ninfer on `127.0.0.1:8000:8000` + `172.17.0.1:8000:8000` again and `docker compose up -d ninfer`;
`sudo rm /etc/sudoers.d/hermes-sleep /usr/local/sbin/hermes-sleep`.

## Gotchas
- **Resume detection must use monotonic deadlines.** The wall clock jumps forward by the whole sleep on resume; a
  `while time.time() < deadline` wait loop ends before it ever checks the suspend offset, so the after-wake steps
  (Signal kick, HA automation reload) silently don't run. Symptom: HA time triggers (heating!) fire hours late.
- **Cloud integrations flap after every wake** (e.g. Roborock goes `unavailable` for ~30 s). Don't feed raw entities
  into the agent's event watch; watch trigger-based template sensors with `not_from`/`not_to: [unavailable, unknown]`.
- **Home Assistant time triggers fire late after a suspend**: HA arms them with `loop.call_at` on the monotonic clock,
  which stands still while suspended. `sleepd` calls `automation.reload` after every wake, which re-arms them.
- **signal-cli keeps a dead websocket** after a suspend until its next keepalive. `kick-signal` kills it (`ss -K` in the
  container's network namespace); queued messages then arrive within seconds. It may print a harmless
  `RTNETLINK answers: Invalid argument`.
- **Hermes gives memory prefetch 8 s** (not configurable). A cold model would make every first message after a sleep use
  plain search order. The voiceproxy therefore holds a message until `/gate/ready` (owner sees "typing…"), and
  `sleepd` pre-starts the model ~100 s before agent cron jobs.
- **The model watchdog raced the unload** once: it probed while `sleepd` stopped the model, saw no API and restarted it
  right before the suspend. The watchdog now only judges the model while `/gate/model` says `up`.
- **Read receipts don't count as activity**: they queue up while asleep and would keep every wake up for the full idle time.
- **`GET /v1/models` never counts as activity** and is answered from `models-cache.json` while the model is down.
- **Matter (python-matter-server) gives up on a node for good** after 10 failed resubscriptions; `matter_guard` restarts
  matter-server when a listed climate entity is unavailable for 15 min (at most every 2 h).
- **SSH sessions may drop** when the box suspends under them (client keepalives). Use `tmux`, or `sleepctl stay`.
- **Not reachable while asleep**: LAN web UIs, SSH, HomeKit-bridge presence updates from Apple Home. Wake by WoL
  (magic packet to the NIC's MAC, e.g. the router's "start computer" button) or wait for the next poll.
- **Desktop**: while GDM runs the gate won't start the model (the GPU memory is taken) and the box doesn't sleep.
