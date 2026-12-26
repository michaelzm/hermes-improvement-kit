"""web_search and web_extract through the local evidence service (~/web-evidence): one search brings the sections that answer the question,
picked from many pages, instead of ten previews. The question itself goes only to that service on this machine; the search engines get
the search words. Service down: SearXNG alone, then Exa, with plain previews. Pages it cannot read (scripts needed): Exa.

Hermes' own web cache must be off (web.cache_enabled: false): what comes back depends on the question, not only on the address."""
import datetime
import json
import logging
import os
import random
import urllib.request
from zoneinfo import ZoneInfo

from plugins.web._common import BaseWebSearchProvider, document, page_error, search_fail
from plugins.web.searxng.provider import SearXNGWebSearchProvider

logger = logging.getLogger("hermes_plugins.web_evidence")
ENOUGH = 3
SHORT = 600       # characters
SERVICE = os.environ.get("WEB_EVIDENCE_URL", "http://host.docker.internal:8102")
_asked: dict[str, str] = {}         # session -> what the person asked in this turn
_for_query: dict[str, str] = {}     # search words -> that question (the search itself is not told which session it belongs to)
_for_url: dict[str, str] = {}       # the same for pages to read
_weak: dict[str, int] = {}          # question -> searches in this turn that found nothing fitting


def _hits(answer) -> list:
    return ((answer or {}).get("data") or {}).get("web") or [] if (answer or {}).get("success") else []


def _fallback(query: str, limit: int) -> dict:
    from plugins.web.keyless_mcp import exa_search_keyless
    return exa_search_keyless(query, min(limit, 10))


def _service(path: str, body: dict, timeout: float) -> dict:
    req = urllib.request.Request(SERVICE + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout) as r:
        return json.load(r)


def _asked_by(store: dict, key: str) -> str:
    return store.pop(key, "")


# Told only "search again", the model searched seven times for a thing that does not exist (2026-12-25).
AGAIN = "None of these passages fits the question well. Search once more with other words (synonyms, English, the exact product or place) before you answer or say that you found nothing."
STOP = ("Several searches for this question found nothing that fits. Stop searching now. Say honestly that you found nothing about it, that the name may be wrong or that it may not exist, "
        "and mention the closest thing you found, if there is one. Do not guess.")


def _evidence(query: str, limit: int) -> dict | None:
    """One call to web-evidence: sources, pages and ranking happen there. None = web-evidence is not usable, search the old way."""
    question = _asked_by(_for_query, query)
    try:
        found = _service("/search", {"query": query, "question": question, "limit": limit}, 20)
    except Exception as e:  # noqa: BLE001
        logger.warning("web-evidence: %s, using plain previews", e)
        return None
    logger.info("evidence %s %s, question known: %s", found.get("evidence"), found.get("stats"), bool(question))
    if not found["results"]:
        return None
    web = []
    for r in found["results"]:
        text = f"FROM THE PAGE{' (published ' + r['date'] + ')' if r['date'] else ''}: " + " [...] ".join(p.replace("\n", " ") for p in r["passages"])
        web.append({"title": r["title"], "url": r["url"], "description": text, "position": len(web) + 1})
    for r in found.get("more", []):
        web.append({"title": r["title"], "url": r["url"], "description": "PREVIEW ONLY: " + r["preview"].replace("\n", " "), "position": len(web) + 1})
    out = {"success": True, "data": {"web": web}}
    if found["evidence"] == "weak":
        tries = _weak[question] = _weak.get(question, 0) + 1 if question else 1
        out["note"] = AGAIN if tries < 3 else STOP
    return out


class WebEvidence(BaseWebSearchProvider):
    NAME = "web_evidence"
    DISPLAY_NAME = "SearXNG + Exa, with evidence"
    KEY_ENV = "SEARXNG_URL"
    EXTRACT = True

    def extract(self, urls: list[str], **_) -> list[dict]:
        """Long pages: outline plus the sections that matter for the question. An address with #full gives the whole page."""
        body = {"urls": [u.split("#full")[0] for u in urls], "full": any("#full" in u for u in urls), "question": next((q for u in urls if (q := _asked_by(_for_url, u))), "")}
        try:
            pages = dict(zip(urls, _service("/read", body, 40)["results"]))
        except Exception as e:  # noqa: BLE001
            logger.warning("web-evidence: %s, asking Exa", e)
            pages = {}
        got = {u: len(pages.get(u, {}).get("text") or "") for u in urls}
        rest = [u for u in urls if got[u] < SHORT]                       # nothing, or so little that the page probably needs scripts
        second = {}
        if rest:
            try:
                from plugins.web.exa.provider import ExaWebSearchProvider
                answer = ExaWebSearchProvider().extract([u.split("#full")[0] for u in rest])
                second = dict(zip(rest, answer)) if len(answer) == len(rest) else {d.get("url"): d for d in answer}
            except Exception as e:  # noqa: BLE001
                logger.warning("Exa: %s", e)
        out = []
        for u in urls:
            p, s = pages.get(u, {}), second.get(u) or {}
            if got[u] and got[u] >= len(s.get("content") or ""):
                text = p["text"]
                if p.get("whole"):
                    text += (f"\n\n[Excerpt: the sections that fit the question, {len(p['text'])} of {p['whole']} characters. Other headings on this page: " + "; ".join(p.get("outline") or ["none"])[:900]
                             + f". If something is missing, call web_extract with {u.split('#')[0]}#full for the whole page.]")
                out.append(document(u, p.get("title") or "", text))
            elif s.get("content"):
                out.append(s)
            else:
                out.append(page_error(u, f"{p.get('error') or s.get('error') or 'not readable'}. Do not guess what the page says; try another result, or the browser if this page matters."))
        return out

    def search(self, query: str, limit: int = 5) -> dict:
        return _evidence(query, max(limit, 10)) or self._previews(query, max(limit, 10))

    def _previews(self, query: str, limit: int) -> dict:
        answer = self._plain(query, limit)
        for h in _hits(answer):
            h["description"] = "PREVIEW ONLY: " + (h.get("description") or "")[:400]
        return answer

    def _plain(self, query: str, limit: int) -> dict:
        try:
            first = SearXNGWebSearchProvider().search(query, limit)
        except Exception as e:  # noqa: BLE001 - the second service is there for exactly this
            first = search_fail(f"SearXNG: {e}")
        if len(_hits(first)) >= min(ENOUGH, limit):
            return first
        logger.warning("SearXNG found %d results (%s), asking Exa", len(_hits(first)), first.get("error") or "no error")
        try:
            second = _fallback(query, limit)
        except Exception as e:  # noqa: BLE001
            second = search_fail(f"Exa: {e}")
        if _hits(second):
            return second
        if _hits(first):
            return first
        return search_fail(f"No web search service answered (SearXNG: {first.get('error') or 'no results'}; Exa: {second.get('error') or 'no results'}). "
                           "Tell the user that the search is down; do not guess addresses or facts.")


# An answer is easier to trust when it says whether it was looked up. SOUL.md has the full rule, but buried in a long text it was
# only followed when pages had been read. (Not as a note on the tool result: that text sits in the block of untrusted web content.)
ORIGIN = ("[Reminder for your answer, do not mention this note. <OWNER_NAME> wants to know where facts come from. Say it briefly in your own words, and keep these three apart:\n"
          "- WEB: pages read for this message (web_extract, browser, or search results marked FROM THE PAGE): name the ones your answer rests on. Only PREVIEW ONLY results: say it was only a quick search.\n"
          "- MEMORY: only what you and <OWNER_NAME> said, did or noted before (memory-context, your saved notes, session_search, earlier in this chat). When it carries the answer, say so, with the day if you know it, "
          "e.g. \"das hattest du mir am 13. Dezember gesagt\", \"das hatten wir gestern schon\". Is it an explanation or opinion you gave earlier without a source? Then always add that, "
          "e.g. \"das hatten wir heute schon, das war mein Allgemeinwissen, nicht nachgeschaut\".\n"
          "- GENERAL KNOWLEDGE: everything you know from your training, such as explanations, facts, tips. Without a search, say so, today for example like this: \"@SAY@\". "
          "Never call this Gedächtnis, Erinnerung or \"aus dem Kopf\", even if earlier answers in this chat did.\n"
          "If an answer mixes them, mark each part, e.g. \"Von dir weiß ich noch: ... Zum Chip allgemein, das ist mein Grundwissen: ...\". \"Nicht nachgeschaut\" belongs only to general knowledge, never to memory. Claim only what is true for this message. "
          "No remark for small talk, arithmetic, your own ideas and creative texts, or <OWNER_NAME>'s own devices, mails, books and documents.]")


# One of these per message: with a fixed example the model opens every answer with the same words.
SAY = ("das ist mein Allgemeinwissen, nicht nachgeschaut", "das weiß ich allgemein, nachgeschaut hab ich es nicht", "ohne WebEvidence, einfach mein Grundwissen",
       "so kenne ich es allgemein, online geprüft hab ich es nicht", "(at the end) Das ist Allgemeinwissen, soll ich es nachprüfen?", "(at the end) Nachgeschaut hab ich dafür nicht, das ist gelerntes Wissen.")


def _calendar(days: int = 15) -> str:
    """The model miscounts weekdays ("28 December 2026 is a Sunday") and then gives wrong opening hours."""
    d = datetime.datetime.now(ZoneInfo(os.environ.get("TZ") or "Europe/Berlin")).date()
    return "[Calendar: " + ", ".join(f"{(x := d + datetime.timedelta(i)):%a} {x.day}.{x.month}." for i in range(days)) + f" The first is today, {d.year}.]"


def _remember(store: dict, key: str, value: str) -> None:
    store.pop(key, None)
    store[key] = value
    while len(store) > 80:
        store.pop(next(iter(store)), None)


def _before_tool(tool_name: str = "", args=None, session_id: str = "", **_) -> None:
    if tool_name == "web_search" and isinstance(args, dict) and _asked.get(session_id):
        _remember(_for_query, str(args.get("query") or ""), _asked[session_id])
    if tool_name == "web_extract" and isinstance(args, dict) and _asked.get(session_id):
        for u in args.get("urls") or []:
            _remember(_for_url, str(u), _asked[session_id])


def _turn_note(platform: str = "", user_message=None, session_id: str = "", **_) -> dict | None:
    _remember(_asked, session_id, user_message[-600:] if isinstance(user_message, str) and platform not in ("homeassistant", "webhook") else "")
    _weak.clear() if len(_weak) > 80 else _weak.pop(_asked[session_id], None)
    return None if platform in ("homeassistant", "cron", "webhook") else {"context": f"{_calendar()}\n{ORIGIN.replace('@SAY@', random.choice(SAY))}"}


def register(ctx) -> None:
    ctx.register_web_search_provider(WebEvidence())
    ctx.register_hook("pre_llm_call", _turn_note)
    ctx.register_hook("pre_tool_call", _before_tool)
