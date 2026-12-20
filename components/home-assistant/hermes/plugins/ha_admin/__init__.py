"""ha_admin: lets Hermes maintain the Home Assistant setup itself (companion to the official `homeassistant` plugin).

Tools: ha_automation_list/get/save/delete/restore, ha_helper_create, ha_registry_list, ha_entity_update,
ha_integrations. Safety: every entity id an automation references must pass HASS_ENTITY_ALLOWLIST and
HASS_ENTITY_DENYLIST (same rules as the official plugin); area/device/floor/label targets, "all", the blocked
service domains and homeassistant.stop/restart are refused. Every save/delete backs up the previous version to
$HERMES_HOME/workspace/ha-backups/; a save whose automation does not load is rolled back automatically.
Settings: HASS_URL, HASS_TOKEN, HASS_ENTITY_ALLOWLIST, HASS_ENTITY_DENYLIST (env or $HERMES_HOME/.env).
"""
from __future__ import annotations

import asyncio
import fnmatch
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HOME = Path(os.environ.get("HERMES_HOME", "/opt/data"))
BACKUP = HOME / "workspace" / "ha-backups"
ENTITY_DOMAINS = {
    "alarm_control_panel", "automation", "binary_sensor", "button", "calendar", "camera", "climate", "counter",
    "cover", "date", "datetime", "device_tracker", "event", "fan", "humidifier", "image", "input_boolean",
    "input_button", "input_datetime", "input_number", "input_select", "input_text", "lawn_mower", "light", "lock",
    "media_player", "notify", "number", "person", "remote", "scene", "schedule", "script", "select", "sensor",
    "siren", "stt", "sun", "switch", "text", "time", "timer", "todo", "tts", "update", "vacuum", "valve",
    "water_heater", "weather", "zone", "conversation", "assist_satellite", "wake_word", "group"}
BLOCKED_SERVICE_DOMAINS = {"shell_command", "command_line", "python_script", "pyscript", "hassio", "rest_command",
                           "script"}
BLOCKED_SERVICES = {"homeassistant.stop", "homeassistant.restart", "homeassistant.reload_all"}
HELPER_TYPES = {"input_boolean", "input_number", "input_datetime", "input_text", "input_select", "input_button",
                "timer", "counter", "schedule"}


def _setting(name: str, default: str = "") -> str:
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in (HOME / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return default


def _patterns(name: str) -> list[str]:
    return [p.strip() for p in _setting(name).split(",") if p.strip()]


def _entity_ok(eid: str) -> bool:
    if any(fnmatch.fnmatch(eid, p) for p in _patterns("HASS_ENTITY_DENYLIST")):
        return False
    allow = _patterns("HASS_ENTITY_ALLOWLIST")
    return not allow or any(fnmatch.fnmatch(eid, p) for p in allow)


def _denied(eid: str) -> bool:
    return any(fnmatch.fnmatch(eid, p) for p in _patterns("HASS_ENTITY_DENYLIST"))


def _http(method: str, path: str, body=None, timeout: int = 30):
    url = (_setting("HASS_URL") or "http://host.docker.internal:8123").rstrip("/") + path
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": f"Bearer {_setting('HASS_TOKEN')}",
                                          "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode()
        return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw


async def _ws(commands: list[dict]) -> list[dict]:
    import aiohttp
    url = (_setting("HASS_URL") or "http://host.docker.internal:8123").rstrip("/").replace("http", "ws", 1) + "/api/websocket"
    out = []
    async with aiohttp.ClientSession() as s, s.ws_connect(url, max_msg_size=0) as ws:
        await ws.receive_json()
        await ws.send_json({"type": "auth", "access_token": _setting("HASS_TOKEN")})
        if (await ws.receive_json()).get("type") != "auth_ok":
            raise RuntimeError("Home Assistant auth failed")
        for i, cmd in enumerate(commands, 1):
            await ws.send_json({"id": i, **cmd})
            while True:
                m = await asyncio.wait_for(ws.receive_json(), 60)
                if m.get("id") == i and m.get("type") == "result":
                    out.append(m)
                    break
    return out


def _ws_sync(commands: list[dict]) -> list[dict]:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_ws(commands))
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, _ws(commands)).result()


def _out(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _err(e: Exception) -> str:
    if isinstance(e, urllib.error.HTTPError):
        try:
            return _out({"error": f"HTTP {e.code}: {e.read().decode()[:400]}"})
        except Exception:  # noqa: BLE001
            return _out({"error": f"HTTP {e.code}"})
    return _out({"error": f"{type(e).__name__}: {e}"})


_ID = re.compile(r"^[a-z0-9_]{1,80}$")
_ENTITY_RE = re.compile(r"(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?![\w(])")


def _walk(o, key=None):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k, v
            yield from _walk(v, k)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v, key)


def _validate(cfg: dict) -> list[str]:
    problems = []
    if not isinstance(cfg, dict):
        return ["config must be a JSON object"]
    if not cfg.get("alias"):
        problems.append("missing alias")
    if not (cfg.get("triggers") or cfg.get("trigger")):
        problems.append("missing triggers")
    if not (cfg.get("actions") or cfg.get("action")):
        problems.append("missing actions")
    for k, v in _walk(cfg):
        if k in ("area_id", "device_id", "floor_id", "label_id"):
            problems.append(f"'{k}' is not allowed; name entities explicitly (entity_id)")
        if k == "entity_id" and (v == "all" or v == ["all"]):
            problems.append("entity_id 'all' is not allowed")
        if k in ("action", "service") and isinstance(v, str) and "." in v and not v.startswith("{{"):
            dom = v.split(".", 1)[0]
            if dom in BLOCKED_SERVICE_DOMAINS or v in BLOCKED_SERVICES:
                problems.append(f"service {v} is blocked")
    text = json.dumps(cfg, ensure_ascii=False)
    for dom, obj in set(_ENTITY_RE.findall(text)):
        if dom not in ENTITY_DOMAINS:
            continue
        eid = f"{dom}.{obj}"
        if dom in ("light", "switch", "climate", "vacuum", "media_player", "input_boolean", "input_number",
                   "input_text", "input_datetime", "input_select", "notify", "tts", "scene", "button", "number",
                   "select", "remote", "cover", "fan", "lock", "automation", "timer", "counter") and \
                obj in _SERVICE_NAMES:
            continue  # a service call like light.turn_on, not an entity
        if not _entity_ok(eid):
            problems.append(f"entity {eid} is outside the allowlist or on the denylist")
    return sorted(set(problems))


_SERVICE_NAMES = {
    "turn_on", "turn_off", "toggle", "set_temperature", "set_hvac_mode", "set_preset_mode", "start", "stop", "pause",
    "return_to_base", "locate", "clean_spot", "send_command", "set_fan_speed", "set_value", "set_datetime",
    "select_option", "press", "increment", "decrement", "reload", "trigger", "media_play", "media_pause",
    "media_stop", "media_next_track", "media_previous_track", "volume_set", "volume_up", "volume_down",
    "volume_mute", "play_media", "select_source", "open_cover", "close_cover", "set_cover_position", "set_percentage",
    "lock", "unlock", "open", "cancel", "finish", "change", "speak", "send_message", "apply", "create", "set_level",
    "set_options", "select_first", "select_last", "select_next", "select_previous", "set_hvac_mode", "join", "unjoin"}


def _backup(aid: str, cfg) -> str:
    d = BACKUP / "automations"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{aid}-{time.strftime('%Y%m%d-%H%M%S')}.json"
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    return str(p)


def _get_cfg(aid: str):
    try:
        return _http("GET", f"/api/config/automation/config/{aid}")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            return None
        raise


def _automation_state(aid: str):
    for s in _http("GET", "/api/states"):
        if s["entity_id"].startswith("automation.") and str(s["attributes"].get("id")) == aid:
            return s
    return None


# ---------------------------------------------------------------- tools
def ha_automation_list(args: dict, **_) -> str:
    try:
        rows = [{"id": s["attributes"].get("id"), "entity_id": s["entity_id"], "alias": s["attributes"].get("friendly_name"),
                 "enabled": s["state"] == "on", "state": s["state"], "last_triggered": s["attributes"].get("last_triggered")}
                for s in _http("GET", "/api/states") if s["entity_id"].startswith("automation.")]
        q = (args.get("search") or "").lower()
        return _out([r for r in rows if not q or q in json.dumps(r, ensure_ascii=False).lower()])
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_automation_get(args: dict, **_) -> str:
    try:
        aid = str(args["id"])
        cfg = _get_cfg(aid)
        return _out(cfg if cfg is not None else {"error": f"no automation with id {aid}"})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_automation_save(args: dict, **_) -> str:
    try:
        aid = str(args["id"])
        if not _ID.match(aid):
            return _out({"error": "id must be lowercase letters, digits, underscores"})
        cfg = args["config"]
        if isinstance(cfg, str):
            cfg = json.loads(cfg)
        problems = _validate(cfg)
        if problems:
            return _out({"error": "refused", "problems": problems})
        old = _get_cfg(aid)
        backup = _backup(aid, old) if old is not None else None
        _http("POST", f"/api/config/automation/config/{aid}", cfg)
        time.sleep(2)
        st = _automation_state(aid)
        if st is None or st["state"] == "unavailable":
            if old is not None:
                _http("POST", f"/api/config/automation/config/{aid}", old)
                return _out({"error": "the new version did not load in Home Assistant (invalid config); the previous "
                                      "version was restored", "backup": backup})
            _http("DELETE", f"/api/config/automation/config/{aid}")
            return _out({"error": "the new automation did not load in Home Assistant (invalid config); it was removed"})
        return _out({"saved": aid, "entity_id": st["entity_id"], "enabled": st["state"] == "on",
                     "created": old is None, "backup_of_previous": backup})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_automation_delete(args: dict, **_) -> str:
    try:
        aid = str(args["id"])
        old = _get_cfg(aid)
        if old is None:
            return _out({"error": f"no automation with id {aid}"})
        backup = _backup(aid, old)
        _http("DELETE", f"/api/config/automation/config/{aid}")
        return _out({"deleted": aid, "backup": backup, "restore_with": "ha_automation_restore"})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_automation_restore(args: dict, **_) -> str:
    try:
        aid = str(args["id"])
        files = sorted((BACKUP / "automations").glob(f"{aid}-*.json"))
        if args.get("list"):
            return _out([f.name for f in files])
        if not files:
            return _out({"error": f"no backups for {aid}"})
        pick = next((f for f in files if f.name == args.get("backup")), files[-1])
        cfg = json.loads(pick.read_text(encoding="utf-8"))
        cur = _get_cfg(aid)
        if cur is not None:
            _backup(aid, cur)
        _http("POST", f"/api/config/automation/config/{aid}", cfg)
        return _out({"restored": aid, "from": pick.name})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_helper_create(args: dict, **_) -> str:
    try:
        typ = args["type"]
        if typ not in HELPER_TYPES:
            return _out({"error": f"type must be one of {sorted(HELPER_TYPES)}"})
        opts = args.get("options") or {}
        if isinstance(opts, str):
            opts = json.loads(opts)
        r = _ws_sync([{"type": f"{typ}/create", "name": args["name"], **opts}])[0]
        if not r.get("success"):
            return _out({"error": r.get("error")})
        return _out({"created": f"{typ}.{r['result'].get('id')}", "config": r["result"],
                     "note": "Hermes can only control it if it matches HASS_ENTITY_ALLOWLIST."})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_registry_list(args: dict, **_) -> str:
    try:
        ents, devs, areas = (m.get("result") or [] for m in _ws_sync(
            [{"type": "config/entity_registry/list"}, {"type": "config/device_registry/list"},
             {"type": "config/area_registry/list"}]))
        aname = {a["area_id"]: a["name"] for a in areas}
        dev = {d["id"]: d for d in devs}
        q = (args.get("search") or "").lower()
        rows = []
        for e in ents:
            if _denied(e["entity_id"]):
                continue
            d = dev.get(e.get("device_id")) or {}
            row = {"entity_id": e["entity_id"], "name": e.get("name") or e.get("original_name"),
                   "device": d.get("name_by_user") or d.get("name"), "model": d.get("model"),
                   "area": aname.get(e.get("area_id") or d.get("area_id")), "integration": e.get("platform"),
                   "disabled": bool(e.get("disabled_by")), "hermes_can_control": _entity_ok(e["entity_id"])}
            if not q or q in json.dumps(row, ensure_ascii=False).lower():
                rows.append(row)
        limit = int(args.get("limit") or 80)
        return _out({"total": len(rows), "entities": rows[:limit], "areas": sorted(aname.values())})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_entity_update(args: dict, **_) -> str:
    try:
        eid = args["entity_id"]
        if _denied(eid) or (args.get("new_entity_id") and _denied(args["new_entity_id"])):
            return _out({"error": "that entity is on the denylist"})
        cmds, areas = [], None
        upd = {"type": "config/entity_registry/update", "entity_id": eid}
        if args.get("name"):
            upd["name"] = args["name"]
        if args.get("new_entity_id"):
            upd["new_entity_id"] = args["new_entity_id"]
        if args.get("area"):
            areas = {a["name"].lower(): a["area_id"] for a in _ws_sync([{"type": "config/area_registry/list"}])[0]["result"]}
            aid = areas.get(args["area"].lower())
            if not aid:
                return _out({"error": f"unknown area; existing: {sorted(areas)}"})
            upd["area_id"] = aid
        if len(upd) == 2:
            return _out({"error": "give name, new_entity_id and/or area"})
        r = _ws_sync([upd])[0]
        return _out({"updated": (r.get("result") or {}).get("entity_entry", {}).get("entity_id") if r.get("success") else None,
                     "error": None if r.get("success") else r.get("error"),
                     "note": "If you renamed the entity_id, update automations that use it (ha_automation_get/save)."})
    except Exception as e:  # noqa: BLE001
        return _err(e)


def ha_integrations(args: dict, **_) -> str:
    try:
        if args.get("reload_entry_id"):
            r = _http("POST", f"/api/config/config_entries/entry/{args['reload_entry_id']}/reload")
            return _out({"reloaded": args["reload_entry_id"], "result": r})
        rows = [{"entry_id": e["entry_id"], "domain": e["domain"], "title": e["title"], "state": e["state"],
                 "reason": e.get("reason"), "disabled": bool(e.get("disabled_by"))}
                for e in _http("GET", "/api/config/config_entries/entry")]
        flows = [{"handler": f.get("handler"), "step": f.get("step_id"), "context": (f.get("context") or {}).get("source")}
                 for f in (_ws_sync([{"type": "config_entries/flow/progress"}])[0].get("result") or [])]
        return _out({"integrations": rows, "pending_setup_or_reauth": flows,
                     "note": "state not 'loaded' = problem; reauth (e.g. Roborock) needs the user in the HA web UI."})
    except Exception as e:  # noqa: BLE001
        return _err(e)


_CFG = {"type": "object", "description": "Full automation config as in Home Assistant's automation editor (YAML as JSON): "
        "alias, description, mode, triggers, conditions, actions."}
SCHEMAS = [
    ({"name": "ha_automation_list", "description": "List all Home Assistant automations (id, alias, enabled, last_triggered). "
      "Use the id with ha_automation_get/save. Turning one on/off temporarily: ha_call_service automation.turn_off/turn_on.",
      "parameters": {"type": "object", "properties": {"search": {"type": "string", "description": "Optional filter text."}}}},
     ha_automation_list, "📋"),
    ({"name": "ha_automation_get", "description": "Get the full config of one automation by id (always read before changing).",
      "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}, ha_automation_get, "📄"),
    ({"name": "ha_automation_save", "description": (
        "Create or replace a Home Assistant automation (id = lowercase_with_underscores; existing id = replace). Send the "
        "COMPLETE config. Validated: only allowlisted entities, explicit entity_id targets (no area/device/label/all), "
        "no script/shell/rest/hassio services. The previous version is backed up; if the new one does not load it is "
        "rolled back. Prefer schedule helpers (input_datetime/input_number/input_text) over hard-coded values."),
      "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "config": _CFG}, "required": ["id", "config"]}},
     ha_automation_save, "💾"),
    ({"name": "ha_automation_delete", "description": "Delete an automation by id (backed up first; ha_automation_restore brings it back). Only when the user asks.",
      "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}, ha_automation_delete, "🗑️"),
    ({"name": "ha_automation_restore", "description": "Restore an automation from its backups (newest by default; list=true shows backups).",
      "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "backup": {"type": "string"},
                                                       "list": {"type": "boolean"}}, "required": ["id"]}}, ha_automation_restore, "⏪"),
    ({"name": "ha_helper_create", "description": (
        "Create a Home Assistant helper (setting) for automations: input_boolean, input_number (options: min, max, step, "
        "initial, unit_of_measurement, mode box/slider), input_datetime (has_date, has_time, initial 'HH:MM:SS'), "
        "input_text (initial, max), input_select (options list), timer, counter, schedule. Name it in German like the "
        "existing ones (e.g. 'Heizung Bad an'); entity id is derived from the name."),
      "parameters": {"type": "object", "properties": {"type": {"type": "string"}, "name": {"type": "string"},
                                                       "options": {"type": "object"}}, "required": ["type", "name"]}},
     ha_helper_create, "🎛️"),
    ({"name": "ha_registry_list", "description": (
        "List ALL entities in Home Assistant with device, model, area, integration and whether you may control them "
        "(hermes_can_control) - use it to find new devices and their entity ids. Read-only."),
      "parameters": {"type": "object", "properties": {"search": {"type": "string"}, "limit": {"type": "integer"}}}},
     ha_registry_list, "🗂️"),
    ({"name": "ha_entity_update", "description": "Rename an entity (friendly name and/or entity_id) or assign it to an area (by area name). Use for new devices.",
      "parameters": {"type": "object", "properties": {"entity_id": {"type": "string"}, "name": {"type": "string"},
                                                       "new_entity_id": {"type": "string"}, "area": {"type": "string"}},
                     "required": ["entity_id"]}}, ha_entity_update, "🏷️"),
    ({"name": "ha_integrations", "description": "Show Home Assistant integrations and their health (loaded / setup_error / needs reauth), pending setup flows; reload_entry_id reloads one integration (first fix for a device that went unavailable).",
      "parameters": {"type": "object", "properties": {"reload_entry_id": {"type": "string"}}}}, ha_integrations, "🩺"),
]


def register(ctx) -> None:
    for schema, fn, emoji in SCHEMAS:
        ctx.register_tool(name=schema["name"], toolset="ha_admin", schema=schema, handler=fn, emoji=emoji,
                          description=schema["description"])
