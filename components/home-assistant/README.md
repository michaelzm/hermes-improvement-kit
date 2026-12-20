# Home Assistant

> Lets the Hermes agent control and *maintain* a smart home (Hue, Matter/Thread thermostats shared with Apple Home,
> a robot vacuum): heating schedule as helpers, an admin plugin with validation/backup/rollback, a handbook skill,
> and watchdogs that report outages in the chat.

## Why
- Apple has no HomeKit API outside Apple devices. Home Assistant (HA) is the bridge: Hue via the Hue Bridge, Matter
  devices via Matter multi-admin (Apple Home stays the main controller, HA is a second one), Roborock via its
  official integration. Hermes talks to HA through the official `homeassistant` plugin.
- The owner wanted the agent to be self-sufficient ("you will be gone one day"): it must change schedules, edit
  automations, add devices and diagnose failures without a human admin. The official plugin only controls/reads,
  and the official HA "MCP Server" integration offers control/state only (no automation editing, no events), so this
  component adds `ha_admin` (automations with validation + backup + auto-rollback, helpers, registry, integration
  health) and a handbook skill.
- Heating is deterministic HA automations; every time/temperature/day is a helper (`input_*`). A schedule change is
  a helper change the agent can make safely, not an automation edit.
- Watchdogs: a no-agent Hermes cron job reports thermostats unreachable for >10 min (and when they are back);
  automation `heizung_nach_ausfall` re-applies the scheduled state when a thermostat comes back or HA restarts.

## Depends on
- `hermes-core` (Hermes in Docker, `~/.hermes` mounted at `/opt/data`), `signal` (event delivery to the chat).
- Host: Docker, host networking (mDNS/Matter/IPv6 need it), ports 8123 (HA UI) and 5580 (Matter server WS, only HA
  uses it). IPv6 on the LAN for Matter over Thread. RAM: HA `mem_limit 1500m`, Matter server `512m`.
- For Thread devices: a Thread border router on the LAN (reference setup: an Apple TV).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/compose.yaml` | `$HOME/homeassistant/compose.yaml` | HA + python-matter-server, host network. Replace `<LAN_INTERFACE>`, `<TIMEZONE>` |
| `host/secrets.env.example` | `$HOME/homeassistant/secrets.env` (600) | HA login, `HASS_TOKEN`, `HA_SETUP_TOKEN` |
| `host/config/configuration.yaml` | `$HOME/homeassistant/config/configuration.yaml` | stock HA default (automations from `automations.yaml`) |
| `host/config/automations.example.yaml` | paste via HA UI or `ha_automation_save` | weekday "away check" rule (presence off + vacuum) |
| `host/ha_ws.py`, `host/ha.sh` | `$HOME/homeassistant/` | run HA WebSocket admin commands with `HA_SETUP_TOKEN`: `./ha.sh '[{"type":"config_entries/flow/progress"}]'` |
| `host/hue_link_wait.sh` | `$HOME/homeassistant/` | waits for the Hue bridge button during a (re)link: `sh hue_link_wait.sh <flow_id>` |
| `host/matter_commission_codes.py` | `$HOME/homeassistant/` | commission Matter devices by pairing code, IP found via mDNS: `name=CODE ...` |
| `host/matter_commission_ip.py` | `$HOME/homeassistant/` | commission one device by code + IPv6 (no discovery) |
| `host/heating_automations.py` | `$HOME/homeassistant/` | generates + uploads the heating automations (source of truth for the first version) |
| `host/thread-route/*` | `install.sh` copies to `/usr/local/sbin` + `/etc/systemd/system` | Thread route with the border router's own ULA as source (timer every 2 min) |
| `hermes/plugins/ha_admin/` | `~/.hermes/plugins/ha_admin/` | toolset `ha_admin` |
| `hermes/skills/smart-home/home-assistant/SKILL.md` | `~/.hermes/skills/smart-home/home-assistant/SKILL.md` | the agent's handbook; adapt entities |
| `hermes/scripts/heating_watch.py` | `~/.hermes/scripts/heating_watch.py` | cron watchdog (no agent) |
| `hermes/soul-smart-home.md` | append to `~/.hermes/SOUL.md` | behaviour rules (always in context) |
| `hermes/hermes.env.example` | append to `~/.hermes/.env` | `HASS_URL`, `HASS_TOKEN`, allow/denylist |
| `hermes/config-snippet.yaml` | merge into `~/.hermes/config.yaml` | plugins, toolsets, watched entities, quiet event channel |

## Install
1. Host files and secrets:
   ```bash
   mkdir -p $HOME/homeassistant/config $HOME/homeassistant/matter
   cp -r host/* $HOME/homeassistant/          # then edit <LAN_INTERFACE> (ip -br link) and <TIMEZONE>
   cp host/secrets.env.example $HOME/homeassistant/secrets.env && chmod 600 $HOME/homeassistant/secrets.env
   cd $HOME/homeassistant && docker compose up -d
   ```
2. Onboarding in the browser: `http://<HOST>:8123` (or `ssh -L 8123:localhost:8123 <HOST>`). The owner creates the
   admin user and types the password into `secrets.env` themselves. Create two long-lived tokens (profile >
   Security): one for Hermes (`HASS_TOKEN`), one for setup scripts (`HA_SETUP_TOKEN`, revoke when done).
3. Integrations: Hue (press the bridge button; `hue_link_wait.sh <flow_id>` polls until linked), Matter (Settings >
   Devices > Add > Matter, server `ws://localhost:5580/ws`), Roborock (official integration, login code by email),
   HomeKit Bridge exposing only `input_boolean.zuhause` (Apple Home arrive/leave automations switch it).
4. Matter devices already in Apple Home: in the Home app, device > settings > "Kopplungsmodus aktivieren" gives a
   code. Then (see Gotchas for why not via the HA UI):
   ```bash
   docker run --rm --network host -v $HOME/homeassistant:/w:ro --entrypoint python3 \
     ghcr.io/home-assistant/home-assistant:stable -I /w/matter_commission_codes.py wohnzimmer=CODE bad=CODE
   ```
5. Thread route fix (owner runs it, needs sudo): `DRYRUN=1 sh $HOME/homeassistant/thread-route/thread-route-fix.sh`
   (prints the chosen source address), then `sudo sh $HOME/homeassistant/thread-route/install.sh`.
6. Helpers (HA UI > Settings > Helpers, or `ha_helper_create` later): `input_boolean.zuhause`,
   `input_number.heizung_komfort` (21), `heizung_absenkung` (17), `heizung_wohnzimmer_aufschlag` (0-10),
   `heizung_bad_morgens` (30), `input_datetime.heizung_morgen` (06:30), `heizung_nacht` (23:00), `heizung_bad_an`
   (06:00), `heizung_bad_aus` (07:30), `heizung_auswaerts_pruefung` (09:00), `input_text.heizung_buero_tage`
   (`fri,sat,sun`). Adapt the climate/plug entity ids at the top of `heating_automations.py`, then
   `cd $HOME/homeassistant && python3 heating_automations.py`. Add the away-check rule from `automations.example.yaml`.
7. Hermes side:
   ```bash
   cp -r hermes/plugins/ha_admin ~/.hermes/plugins/
   mkdir -p ~/.hermes/skills/smart-home && cp -r hermes/skills/smart-home/home-assistant ~/.hermes/skills/smart-home/
   cp hermes/scripts/heating_watch.py ~/.hermes/scripts/
   cat hermes/hermes.env.example >> ~/.hermes/.env     # then fill HASS_TOKEN
   cat hermes/soul-smart-home.md >> ~/.hermes/SOUL.md  # adapt entity ids
   # merge hermes/config-snippet.yaml into ~/.hermes/config.yaml, then:
   H="docker exec -u hermes hermes hermes"
   $H cron create "every 5m" --name "Heizungs-Wächter" --script heating_watch.py --no-agent --deliver signal --no-wrap-response
   cd ~/hermes && docker compose restart
   ```

## Configuration
- Secrets (names only): `HA_USER`, `HA_PASSWORD`, `HASS_TOKEN`, `HA_SETUP_TOKEN` in `$HOME/homeassistant/secrets.env`;
  `HASS_TOKEN` also in `~/.hermes/.env` (same value). The HA token user must be admin for `ha_admin`
  (automation config API, registry).
- `HASS_ENTITY_ALLOWLIST` / `HASS_ENTITY_DENYLIST` (glob, comma separated) limit both the official plugin and
  `ha_admin`. Denylist `*server*`: name the smart plug that powers the AI server "Server", and the agent can never
  switch itself off. Locks, alarms, cameras, plain switches stay off the allowlist until the owner decides.
- `ha_admin` refuses automations that use area/device/floor/label targets, `entity_id: all`, or services from
  `shell_command`, `command_line`, `python_script`, `pyscript`, `hassio`, `rest_command`, `script`, and
  `homeassistant.stop/restart/reload_all`. Every save/delete backs up the previous version to
  `~/.hermes/workspace/ha-backups/automations/`; a save whose automation does not load is rolled back automatically.
- Events into the chat: `platforms.homeassistant.extra.watch_entities` (presence, vacuum, vacuum error) with
  `deliver: signal`, `deliver_mode: session`. SOUL rules decide what to say; the agent answers `NO_REPLY` to stay
  silent. Keep the homeassistant platform's display settings quiet (no tool progress, no interim messages).
- Heating defaults on the reference machine: comfort 21 °C, lowered 17 °C, living room surcharge +7 °C (thermostat
  in a warm corner), office heated only on office days while the office plug is on (off 20 min after the plug goes
  off), bathroom 06:00 at 30 °C -> 07:30 off when at home, everything lowered/off when away or after 23:00.

## Verify
```bash
docker ps --filter name=homeassistant --filter name=matter-server --format '{{.Names}} {{.Status}}'   # both Up
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8123/                                     # 200
systemctl status thread-route-fix.timer --no-pager | head -3                                         # active (waiting)
DRYRUN=1 sh $HOME/homeassistant/thread-route/thread-route-fix.sh                                     # src=<stable fd.. address>
ping -6 -c2 -I <that src> <a thermostat's OMR/Thread address>                                       # replies
docker exec -u hermes hermes hermes cron list | grep -i heizung                                      # job present
```
In the chat: "Wie warm ist es im Bad?" (uses `ha_get_state`), "Zeig mir die Automationen" (`ha_automation_list`),
"Stell die Komforttemperatur auf 21,5" (helper change, read back, one-line confirmation).

## Rollback
- Agent side: remove `ha_admin` and `homeassistant` from `plugins.enabled` and the platform toolsets, delete the
  cron job (`hermes cron list` / `hermes cron remove <id>`), remove the SOUL section, restart Hermes.
- An automation change: `ha_automation_restore` (newest backup by default) or the JSON files in
  `~/.hermes/workspace/ha-backups/automations/`.
- Thread route fix: `sudo systemctl disable --now thread-route-fix.timer`, delete the two units and
  `/usr/local/sbin/thread-route-fix.sh`, `sudo ip -6 route flush proto static metric 50`.
- Whole HA: `cd $HOME/homeassistant && docker compose down` (config and Matter fabric stay in `config/`, `matter/`;
  back both up: the Matter folder holds the fabric credentials).

## Gotchas
- **Matter commissioning in the HA UI fails next to avahi**: python-matter-server's own mDNS does not see the devices
  when avahi-daemon runs on the host. `matter_commission_codes.py` finds each device's IP via zeroconf
  (`_matterc._udp`, matched by the discriminator in the pairing code) and calls `commission_on_network` with `ip_addr`.
- **Thread border router only answers its own ULA**: the Apple TV border router replies only to traffic whose source
  address is in its own on-link ULA prefix; Linux, which marks that address "deprecated", picks another source (e.g.
  the router's ULA), so all Thread devices look unreachable. `thread-route-fix.sh` copies every RA route via a
  non-default router with `src` = a stable address from the border router's prefix (metric 50).
- **v1 of that fix broke overnight**: it chose "the first deprecated fd address"; when a privacy address of the
  internet router became deprecated, every thermostat went unavailable at 05:47. v2 picks the on-link `fd` prefix
  that is NOT routed via the default gateway and in it the stable (non-temporary) address. Check with `DRYRUN=1`.
- **Missed schedule steps after an outage**: a thermostat that was unavailable at "Bad an" stays off all day.
  Automation `heizung_nach_ausfall` (in `heating_automations.py`) re-applies the scheduled state 30 s after a
  thermostat leaves `unavailable` or HA starts.
- **A thermostat in a warm corner** read 6-7 °C too warm and the Eve's own offset only goes to -2.5 °C: all heating
  automations add `input_number.heizung_wohnzimmer_aufschlag` to that room's setpoint (capped at 30 °C). A separate
  room sensor with setpoint compensation would be the clean fix.
- **Events are not the user talking**: without SOUL rules the agent answered every presence/vacuum state change.
  The rules say what to report (finished runs, errors, the morning away rule) and when to answer `NO_REPLY`.
- **Roborock** appeared only after the robot was re-enabled in the Roborock app and the HA entry was reloaded;
  reauth needs the owner in the HA web UI (code by email).
- **The agent edits automations over time**: after setup, `heating_automations.py` is no longer the full truth;
  `ha_automation_list` / the backups show the live state.
- **HA auto-adds integrations** during onboarding (Sonos, Radio Browser, Shopping list, Google Translate TTS); they
  are harmless; the agent only sees what the allowlist permits.
