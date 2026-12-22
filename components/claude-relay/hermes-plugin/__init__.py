"""While the owner runs a Claude Code session over Signal (/claudean ... /claudeaus), the agent must not answer.

The relay (~/claude-relay on the host, systemd user service) reads and answers those messages itself. This hook only
drops them on the agent's side: the commands always ("/c ..." and replies to "🤖 Claude" messages too: they belong to a Claude
session in a terminal), everything else from the owner's DM while the relay reports active.
"""
import json, time, urllib.request

CMDS = {"/claudean", "claudean", "/claude an", "claude an", "/claudeaus", "claudeaus", "/claude aus", "claude aus",
        "/claudestopp", "claudestopp", "/claudestop", "/claude stopp"}
_cache = {"t": 0.0, "active": False}


def relay_active() -> bool:
    if time.time() - _cache["t"] > 2:
        try:
            with urllib.request.urlopen("http://host.docker.internal:8099/status", timeout=2) as r:
                _cache["active"] = bool(json.load(r).get("active"))
        except Exception:  # noqa: BLE001 - relay down: the agent answers normally
            _cache["active"] = False
        _cache["t"] = time.time()
    return _cache["active"]


def on_dispatch(event=None, **_):
    try:
        src = getattr(event, "source", None)
        if src is None or getattr(getattr(src, "platform", None), "value", "") != "signal" or getattr(src, "chat_type", "dm") != "dm":
            return None
        low = " ".join((event.text or "").lower().split())
        if low in CMDS:
            return {"action": "skip", "reason": "claude relay command"}
        if low.split(" ")[0] in ("/c", "/claude") or (getattr(event, "reply_to_text", None) or "").lstrip().startswith("🤖 Claude"):
            return {"action": "skip", "reason": "for the Claude session in the terminal"}
        if relay_active():
            return {"action": "skip", "reason": "claude relay session active"}
    except Exception:  # noqa: BLE001
        pass
    return None


def register(ctx) -> None:
    ctx.register_hook("pre_gateway_dispatch", on_dispatch)
