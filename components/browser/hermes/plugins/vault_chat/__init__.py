"""vault_chat: manage Hermes' browser vault from chat (now Signal; written for Telegram) with deterministic slash commands.
Also answers a plain /help with a vault section in front of Hermes' own help (which never lists plugin commands).

The commands are handled here, in code, before any agent turn: the model never sees the arguments, so a
password is not part of the conversation, the session archive or the memory provider. After reading the
message, the bot deletes it from the chat (Telegram allows bots to delete messages in private chats for 48h).

  /vault_add <site> <login> <password>   e.g. /vault_add account.rewe.de max@example.com geheim 123
  /vault_list                            saved logins (no passwords)
  /vault_remove <id>                     delete one (id from /vault_list)

Logins are stored in the local encrypted vault (agent/vault_store.py, the same one `hermes vault add` writes),
and browser_vault fills them only on exactly that origin.
Limits: the message passes through Telegram's servers (bot chats are not end-to-end encrypted) until it is
deleted, and the vault key lives next to the vault in HERMES_HOME.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

ADD_USAGE = ("Format: /vault_add <seite> <login> <passwort>\n"
             "Beispiel: /vault_add account.rewe.de max@example.com MeinPasswort\n"
             "<seite> muss die Adresse der Login-Seite sein (genau diese wird befüllt).")


def _bot_token() -> str:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    if token:
        return token
    try:
        home = Path(os.environ.get("HERMES_HOME", "/opt/data"))
        for line in (home / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("TELEGRAM_BOT_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


async def _delete_trigger(source) -> bool:
    """Delete the message that carried the command (it may hold a password)."""
    chat_id, message_id = getattr(source, "chat_id", None), getattr(source, "message_id", None)
    if not chat_id or not message_id:
        return False
    ref = getattr(source, "_transport_adapter_ref", None)
    adapter = ref() if callable(ref) else None
    if adapter is not None and hasattr(adapter, "delete_message"):
        try:
            if await adapter.delete_message(str(chat_id), str(message_id)):
                return True
        except Exception as e:  # noqa: BLE001
            logger.warning("vault_chat: adapter delete failed: %s", type(e).__name__)
    token = _bot_token()
    if not token:
        return False

    def call() -> bool:
        body = json.dumps({"chat_id": chat_id, "message_id": int(message_id)}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/deleteMessage", data=body,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return bool(json.load(r).get("result"))
        except Exception as e:  # noqa: BLE001 - never log the URL (it holds the token)
            logger.warning("vault_chat: Bot API delete failed: %s", type(e).__name__)
            return False
    return await asyncio.to_thread(call)


def _identifier_type(login: str) -> str:
    if "@" in login:
        return "email"
    if re.fullmatch(r"\+?[\d /-]{6,}", login):
        return "phone"
    return "username"


def _mask(login: str) -> str:
    if "@" in login:
        name, _, domain = login.partition("@")
        return f"{name[:1]}•••@{domain}"
    return login[:2] + "•••" if len(login) > 3 else "•••"


def _private_only(source) -> str | None:
    if getattr(source, "chat_type", "dm") not in ("dm", None, ""):
        return "Nur im privaten Chat mit dem Bot erlaubt."
    return None


async def vault_add(raw_args: str, *, source=None) -> str:
    deleted = await _delete_trigger(source) if source is not None else False
    note = ("Deine Nachricht wurde gelöscht." if deleted else
            "⚠️ Bitte lösche deine Nachricht mit dem Passwort jetzt selbst (lange drücken → Löschen → Für mich löschen).") if source is not None else ""
    if source is not None and (err := _private_only(source)):
        return f"{err} {note}"
    parts = (raw_args or "").strip().split(None, 2)
    if len(parts) < 3:
        return f"{ADD_USAGE}\n{note}"
    site, login, password = parts[0], parts[1], parts[2].strip()
    try:
        from agent.vault_store import get_vault_store, normalize_origin
        origin = normalize_origin(site if "://" in site else f"https://{site}")
        store = get_vault_store()
        replaced = [m.id for m in store.list_items()
                    if m.kind == "login" and m.origin == origin and (m.identifier or "") == login]
        meta = store.add_item(kind="login", label=origin.split("://", 1)[-1], origin=origin, secret={
            "identifier_type": _identifier_type(login), "identifier": login, "password": password})
        for old in replaced:
            store.remove_item(old)
    except Exception as e:  # noqa: BLE001 - message must not echo the arguments
        logger.warning("vault_chat: add failed: %s", type(e).__name__)
        return f"❌ Nicht gespeichert ({type(e).__name__}: {str(e)[:120]}). {note}"
    finally:
        password = ""  # noqa: F841 - drop the reference early
    action = "Aktualisiert" if replaced else "Gespeichert"
    return (f"✅ {action}: {origin} · {_mask(login)} · {meta.id}\n"
            f"<ASSISTANT_NAME> kann diesen Login auf genau dieser Seite ausfüllen, ohne das Passwort zu sehen. {note}")


def vault_list(raw_args: str = "", *, source=None) -> str:
    from agent.vault_store import get_vault_store
    items = [m for m in get_vault_store().list_items() if m.kind == "login"]
    if not items:
        return "Der Vault ist leer. Hinzufügen: /vault_add <seite> <login> <passwort>"
    lines = [f"• {m.id} · {m.origin} · {_mask(m.identifier or '')}" for m in items]
    return "Gespeicherte Logins (ohne Passwörter):\n" + "\n".join(lines)


def vault_remove(raw_args: str, *, source=None) -> str:
    item_id = (raw_args or "").strip()
    if not item_id:
        return "Format: /vault_remove <id> (IDs siehe /vault_list)"
    from agent.vault_store import get_vault_store
    return f"🗑️ Gelöscht: {item_id}" if get_vault_store().remove_item(item_id) else f"Nicht gefunden: {item_id}"


VAULT_HELP = (
    "🔑 **Passwörter (Vault)**\n"
    "`/vault_add <seite> <login> <passwort>` -- Login speichern, z. B. `/vault_add account.rewe.de max@example.com MeinPasswort`. "
    "<seite> ist die Adresse der Login-Seite; <ASSISTANT_NAME> füllt den Login nur genau dort aus und sieht das Passwort nie.\n"
    "`/vault_list` -- gespeicherte Logins anzeigen (ohne Passwörter)\n"
    "`/vault_remove <id>` -- Login löschen (ID aus /vault_list)\n"
    "⚠️ Nach /vault_add deine Nachricht selbst löschen (lange drücken → Löschen → Für mich löschen): "
    "<ASSISTANT_NAME> kann Nachrichten in Signal nicht für dich löschen.\n"
)
HELP_WORDS = {"/help", "/hilfe"}


def _owners() -> set[str]:
    out = set()
    for k, v in os.environ.items():
        if k.endswith("_ALLOWED_USERS"):
            out |= {x.strip() for x in v.split(",") if x.strip()}
    return out


def _hermes_help() -> str:
    from gateway.slash_commands import _execute
    return _execute("help", args="", options={"page_size": 20}).text


async def _help_dispatch(event=None, gateway=None, **_):
    """Plain /help in the owner's DM: the vault section first, then Hermes' own help unchanged.
    Hermes' help lists only its built-in and skill commands, never plugin commands.
    /help <page|skills|filter> is left to Hermes."""
    try:
        if event is None or getattr(event, "source", None) is None or gateway is None:
            return None
        if " ".join((event.text or "").lower().split()) not in HELP_WORDS:
            return None
        sender = {event.source.user_id, getattr(event.source, "user_id_alt", None)} - {None, ""}
        if not sender & _owners() or getattr(event.source, "chat_type", "dm") != "dm":
            return None
        adapter = gateway.adapters.get(event.source.platform)
        if adapter is None:
            return None
        try:
            body = _hermes_help()
        except Exception as e:  # noqa: BLE001 - still show the vault part
            logger.warning("vault_chat: Hermes help failed: %s", type(e).__name__)
            body = "(Hermes-Befehlsliste gerade nicht verfügbar: /help 1)"
        await adapter.send(event.source.chat_id, VAULT_HELP + "\n" + body)
        return {"action": "skip", "reason": "vault_chat: help with vault section"}
    except Exception as e:  # noqa: BLE001 - never block a message: fall back to Hermes' help
        logger.warning("vault_chat: help hook failed: %s", type(e).__name__)
        return None


def register(ctx) -> None:
    ctx.register_hook("pre_gateway_dispatch", _help_dispatch)
    ctx.register_command("vault_add", vault_add, description="Login im Vault speichern (Nachricht danach selbst löschen)",
                         args_hint="<seite> <login> <passwort>")
    ctx.register_command("vault_list", vault_list, description="Gespeicherte Logins anzeigen (ohne Passwörter)")
    ctx.register_command("vault_remove", vault_remove, description="Login aus dem Vault löschen", args_hint="<id>")
