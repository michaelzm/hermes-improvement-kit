"""Elevated permissions via chat (Freigabe).

The agent never refuses for lack of permission and never pushes the work back to <OWNER_NAME>: it requests the matching
capability. The Freigabe service (~/freigabe on the host) sends <OWNER_NAME> a card on Signal; only their 👍 there grants it,
and the service itself carries it out (e.g. opens the shop checkout for one order) with credentials this container
does not have. Capabilities and their rules live on the host; this plugin can only list, request, check, finish.
"""
import json, os, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path


def _setting(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name]
    try:
        for line in (Path(os.environ.get("HERMES_HOME", "/opt/data")) / ".env").read_text().splitlines():
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def _call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request((_setting("FREIGABE_URL") or "http://host.docker.internal:8098") + path,
                                 data=json.dumps(body).encode() if body is not None else None, method=method,
                                 headers={"Authorization": f"Bearer {_setting('FREIGABE_TOKEN')}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return {"error": json.load(e).get("error", str(e))}
        except Exception:  # noqa: BLE001
            return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": f"Freigabe service unreachable: {type(e).__name__}"}


NEXT = {
    "approved": "GRANTED. Do exactly what the request described, nothing more (minutes_left = time window). Follow the matching "
                "skill. If reality differs from what <OWNER_NAME> approved (price, items, slot, recipient ...), stop and call "
                "permission_cancel with the reason. When finished call permission_done with a short result.",
    "pending": "<OWNER_NAME> has not decided yet. Tell them in one sentence that the 🔐 card is waiting for their 👍; when they say they "
               "reacted, call permission_status.",
    "denied": "<OWNER_NAME> declined. Do not do it, and do not try another route.",
    "expired": "No decision in time; nothing happened. Ask again only if they still want it.",
    "timeout": "The time window ran out and it is locked again. Tell <OWNER_NAME>; request again if needed.",
    "done": "Finished and locked again.",
    "cancelled": "Cancelled and locked again.",
}


def _out(r: dict) -> str:
    if "status" in r:
        r["next"] = NEXT.get(r["status"], "")
    return json.dumps(r, ensure_ascii=False, indent=1)


def _wait(rid: str, seconds: int) -> dict:
    end, r = time.time() + seconds, {}
    while time.time() < end:
        r = _call("GET", f"/requests/{rid}")
        if r.get("status") != "pending":
            return r
        time.sleep(4)
    return r


LIST = {"name": "permission_capabilities", "description": (
    "List the elevated permissions you can request from <OWNER_NAME> (id, what it allows, time window). Use it when something is "
    "blocked or not allowed for you by default (e.g. shop checkout) - instead of refusing or asking them to do it themselves."),
    "parameters": {"type": "object", "properties": {}}}
REQUEST = {"name": "permission_request", "description": (
    "Ask <OWNER_NAME> on Signal for an elevated permission (a 🔐 card they approve with 👍). Only when they asked for the result. "
    "details must say exactly what will happen (e.g. shop, pickup slot, number of items, total, item list). Waits up to "
    "~4 minutes for their decision. On approved the host carries out the permission (e.g. opens checkout for one order); you "
    "cannot approve, extend or reopen anything yourself."),
    "parameters": {"type": "object", "properties": {
        "capability": {"type": "string", "description": "id from permission_capabilities, e.g. rewe_bestellen"},
        "reason": {"type": "string", "description": "one short line why (in German), e.g. 'Du hast gesagt: bestell für 18–19 Uhr'"},
        "details": {"type": "string", "description": "German, exactly what will happen; for orders: Markt, Slot, Anzahl Artikel, Summe, then one line per item with price"}},
        "required": ["capability", "reason", "details"]}}
STATUS = {"name": "permission_status", "description": "Status of a permission request (pending/approved/denied/expired/timeout/done/cancelled); waits up to ~2 min while pending.",
          "parameters": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}}
DONE = {"name": "permission_done", "description": "Report that the approved action is finished (locks it again). result: short German summary, e.g. order number and final total.",
        "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "result": {"type": "string"}}, "required": ["id", "result"]}}
CANCEL = {"name": "permission_cancel", "description": "Abort a permission request or an approved permission without finishing it (locks it again). Give the reason in German.",
          "parameters": {"type": "object", "properties": {"id": {"type": "string"}, "reason": {"type": "string"}}, "required": ["id", "reason"]}}


def permission_capabilities(args: dict, **_) -> str:
    return json.dumps(_call("GET", "/capabilities"), ensure_ascii=False, indent=1)


def permission_request(args: dict, **_) -> str:
    r = _call("POST", "/requests", {k: args.get(k) for k in ("capability", "reason", "details")})
    return _out(_wait(r["id"], 240) if r.get("status") == "pending" else r)


def permission_status(args: dict, **_) -> str:
    rid = urllib.parse.quote(str(args["id"]))
    r = _call("GET", f"/requests/{rid}")
    return _out(_wait(rid, 120) if r.get("status") == "pending" else r)


def permission_done(args: dict, **_) -> str:
    return _out(_call("POST", f"/requests/{urllib.parse.quote(str(args['id']))}/done", {"result": args.get("result")}))


def permission_cancel(args: dict, **_) -> str:
    return _out(_call("POST", f"/requests/{urllib.parse.quote(str(args['id']))}/cancel", {"result": args.get("reason")}))


def _card_reply(event=None, **_):
    """Quoted replies to a 🔐 Freigabe card ("ja", "nein", ...) are decided by the Freigabe service; the agent never sees them."""
    try:
        quoted = (getattr(event, "reply_to_text", None) or "").lstrip()
        if quoted.startswith("🔐 Freigabe"):
            return {"action": "skip", "reason": "freigabe: card reply handled by the Freigabe service"}
    except Exception:  # noqa: BLE001
        pass
    return None


def register(ctx) -> None:
    ctx.register_hook("pre_gateway_dispatch", _card_reply)
    for schema, fn, emoji in ((LIST, permission_capabilities, "🔐"), (REQUEST, permission_request, "🔐"),
                              (STATUS, permission_status, "🔐"), (DONE, permission_done, "✅"), (CANCEL, permission_cancel, "🔒")):
        ctx.register_tool(name=schema["name"], toolset="freigabe", schema=schema, handler=fn, emoji=emoji,
                          description=schema["description"])
