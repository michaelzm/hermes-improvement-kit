---
name: home-assistant
description: "<OWNER_NAME>'s smart home (Home Assistant on <HOST>): devices, heating/vacuum routines, how to change schedules and automations safely, add new devices, and fix problems without outside help."
version: 1.0.0
author: hermes-improvement-kit
license: MIT
platforms: [linux]
metadata:
  hermes:
    tags: [Smart Home, Home Assistant, Heating, Vacuum, Automations, Matter]
    related_skills: []
---
# Home Assistant: run and maintain <OWNER_NAME>'s smart home

<!-- Kit note: this is the handbook from the reference setup (Hue, 3 Eve Thermo via Matter/Thread on an Apple TV,
Roborock, presence from Apple Home). Replace the entity ids and defaults below with your own devices; keep the
structure (setup, devices, routines+helpers table, change procedure, new devices, troubleshooting). -->

You are the one who maintains this setup. Use it whenever the user asks about lights, heating, the vacuum,
presence, schedules, automations, new devices, or something in the home not working.

## Setup (where things live)
- Home Assistant in Docker on <HOST> (host network), web UI http://<HOST>:8123. The owner's login is in
  ~/homeassistant/secrets.env on the host; only the user can read it. Config: ~/homeassistant/ on the host; its
  README documents everything. Python Matter server next to it (ws://localhost:5580).
- Your tools: `homeassistant` (ha_list_entities, ha_get_state, ha_list_services, ha_call_service) to control and read;
  `ha_admin` (ha_automation_list/get/save/delete/restore, ha_helper_create, ha_registry_list, ha_entity_update,
  ha_integrations) to maintain. You may only touch entities in HASS_ENTITY_ALLOWLIST; anything named "Server"
  (e.g. the plug that may power this machine itself) is on the denylist on purpose - never try to work around it.
- Events: state changes of input_boolean.zuhause, vacuum.roborock_s7 and sensor.roborock_s7_staubsauger_fehler are
  sent into your chat (plugin watch_entities). How to react: see SOUL.md.

## Devices
- Hue (via the Hue Bridge): light.*, scene.*. "Steckdose Büro" light.office_steckdose_buro = the owner works at home;
  read freely, never switch it unasked. Bürolicht light.office_burolicht.
- Heating, 3x Eve Thermo (Matter over Thread, also in Apple Home): climate.heizung_wohnzimmer, climate.heizung_buro,
  climate.heizung_bad; battery sensor.heizung_*_batterie; valve position sensor.*_ventilstellung*; built-in offset
  number.*_temperatur_korrektur* (range -2.5..+2.5). The living room one sits in a warm corner and reads ~6-7 °C too warm.
- Roborock S7: vacuum.roborock_s7, sensor.roborock_s7_* (status, battery, error, brushes/filter), select.* for modes.
- Presence: input_boolean.zuhause, switched by Apple Home (iPhone arrive/leave via HomeKit Bridge "HASS Bridge",
  which exposes only this switch), by the office plug (on -> home) and by the user telling you.

## The routines (automations) and their settings
All values below are helpers you change with ha_call_service; the automations read them, so a schedule change is a
helper change, not an automation edit.
| Setting | Entity | Default |
|---|---|---|
| Comfort / lowered temperature | input_number.heizung_komfort / heizung_absenkung | 21 / 17 °C |
| Living room surcharge (warm corner) | input_number.heizung_wohnzimmer_aufschlag | 7 °C |
| Morning / night | input_datetime.heizung_morgen / heizung_nacht | 06:30 / 23:00 |
| Bathroom on / off, its temperature | input_datetime.heizung_bad_an / heizung_bad_aus, input_number.heizung_bad_morgens | 06:00 / 07:30, 30 °C |
| Office days | input_text.heizung_buero_tage (mon,tue,wed,thu,fri,sat,sun) | fri,sat,sun |
| Away check on weekdays | input_datetime.heizung_auswaerts_pruefung | 09:00 |

Automations (ids): heizung_zuhause, heizung_weg, heizung_nacht, heizung_morgen, heizung_bad_morgens,
heizung_buro_arbeiten, heizung_buro_feierabend, heizung_temperatur_geaendert, heizung_nach_ausfall,
werktags_9uhr_auswaerts.
- Living room: comfort+surcharge when home between morning and night, otherwise lowered+surcharge (capped at 30 °C).
- Office: comfort only on office days while the office plug is on; off 20 min after the plug goes off.
- Bathroom: on at Bad-an at the bathroom temperature (if home), off at Bad-aus.
- Away or night: office and bathroom off, living room lowered.
- Weekdays at the away-check time: office plug off and Bürolicht not on -> zuhause off and, if the vacuum is docked
  with >= 30 % battery, vacuum.start.
- A change of komfort/absenkung/aufschlag/office days re-applies the living room and office immediately.
- heizung_nach_ausfall: when a thermostat comes back from "unavailable" (or HA restarts), all rooms get the state
  the schedule wants right now (otherwise e.g. a missed "Bad an" would be lost for the day).
Temporary pause (e.g. vacation): ha_call_service automation.turn_off on the relevant automations, and turn them
back on later (tell the user which ones you paused). Or switch input_boolean.zuhause off.

## Changing things - procedure
1. Settle what the user wants in one sentence. Ask if it is ambiguous (which room, every day or once?).
2. Prefer, in this order: change a helper value -> pause/resume an automation -> edit an automation -> new automation.
3. Editing: ha_automation_get the current config, change only what is needed, ha_automation_save the COMPLETE config
   with the same id. New values that the user may want to tune later become helpers first (ha_helper_create), then
   the automation reads them (time trigger `at: input_datetime.x`, template `states('input_number.x')|float(21)`).
4. Use explicit entity_id targets only; climate.set_temperature with data {hvac_mode: heat, temperature: ...}; off =
   climate.set_hvac_mode {hvac_mode: off}. Living room setpoints always include the surcharge (see existing configs).
5. Read the result back (ha_get_state / ha_automation_get) and tell the user in one or two plain sentences what
   changed. If something went wrong: ha_automation_restore.
Never edit automations on your own initiative; only when the user asked. Never delete one without being asked.

## New devices
- New Hue lamps: user adds them in the Hue app; they appear automatically. Then ha_registry_list (search) and
  ha_entity_update to give a German name and area. They are controllable right away (light.*).
- New Matter/Thread devices (e.g. more Eve): pairing needs the user at the host: in Apple Home -> device ->
  "Kopplungsmodus aktivieren" gives a code, then on <HOST>:
  `docker run --rm --network host -v ~/homeassistant:/w:ro --entrypoint python3 ghcr.io/home-assistant/home-assistant:stable -I /w/matter_commission_codes.py raum=CODE`
  (finds the device by mDNS and commissions it by IP; HA's own Matter discovery does not work next to avahi). Then rename.
- Device types outside the allowlist (locks, alarm, cameras, plain switches) stay off-limits until the user extends
  HASS_ENTITY_ALLOWLIST in ~/.hermes/.env (user decision; restart Hermes afterwards).

## Troubleshooting
| Symptom | Check | Fix |
|---|---|---|
| A thermostat is "unavailable" | ha_get_state; others too? | All of them at once = the Thread route on the host (it must use the border router's own ULA address as source). Tell the user: `systemctl status thread-route-fix.timer`, `DRYRUN=1 sh ~/homeassistant/thread-route/thread-route-fix.sh` (shows the chosen source) and, if needed, `sudo sh ~/homeassistant/thread-route/install.sh`. The Apple TV (border router) must be on. When they come back, heizung_nach_ausfall restores the scheduled state by itself; the Heizungs-Wächter cron reports outages. |
| Vacuum unavailable / commands fail | ha_integrations (roborock state) | reload the entry; if it says reauth: the user logs in again in the HA web UI (Settings > Devices > Roborock), code comes by email. |
| Hue lights unavailable | ha_integrations (hue) | reload; the Hue bridge must be online. |
| Room too cold/warm | ventilstellung sensor, setpoint | living room: surcharge +/-1 °C; others: comfort temperature or Eve offset. |
| An automation did something odd | ha_automation_list (last_triggered), ha_automation_get | explain, fix with the procedure above, or restore from backup. |
| Home Assistant itself not reachable | ha_list_entities errors | tell the user: `cd ~/homeassistant && docker compose up -d` on <HOST>. |
