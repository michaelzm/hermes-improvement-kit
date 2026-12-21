"""Hermes memory recall: Qwen4 query rewrite -> one Hindsight search -> Qwen4 pick (added 2026-12-20).

Hooked into the Hindsight plugin by the block at the end of plugins/hindsight/__init__.py.
~/hermes/qwen-pick-hook.sh (run at every Hermes container start) re-adds that block after a
plugin update. Background and measurements: components/memory-hindsight/README.md of the kit.

Automatic recall (every non-trivial message):
 1. Qwen4 (thinking off) turns the message into a standalone search query. It sees the last
    3 exchanges of this chat (from state.db); the assistant's last reply resolves follow-ups like
    "Stimmt nicht" ("that's wrong"), older exchanges only clear back-references.
 2. One Hindsight recall with "message + rewrite". The bank's cross-encoder reranker is off
    (enable_reranking=false), so this is Hindsight's fused order (semantic, keyword, graph).
    The first 50 results are the candidates.
 3. Qwen4 picks up to 20 that help, most useful first. Empty or failed pick: first 10 in
    search order. Failed rewrite: the message alone is searched.
The hindsight_recall tool skips step 1: the agent already writes a standalone query.

Both model calls are plain one-shot requests to the model server: no Hermes session, nothing
stored in state.db, nothing retained to Hindsight. Single-bank setups only.

Set OWNER_NAME and ASSISTANT_NAME below: the prompts name the person and the assistant.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import time
import urllib.request
from contextlib import closing

OWNER_NAME = "<OWNER_NAME>"          # the person the memory is about (as named in your chats)
ASSISTANT_NAME = "<ASSISTANT_NAME>"  # the agent's persona name

LLM_URL = "http://host.docker.internal:8000/v1/chat/completions"
GATE_URL = "http://host.docker.internal:8000/gate/model"  # sleep controller (~/sleep): is the model loaded?
MODEL = "qwen4"
CANDIDATES = 50          # first-stage results shown to the picker
PICK_MAX = 20            # memories the agent gets at most
FALLBACK = 10            # search-order results used when the pick is empty or fails
HISTORY_EXCHANGES = 3    # the owner's last N messages (and the replies) for the rewrite
RECALL_MAX_TOKENS = 8192  # token budget of the recall call; 50 observations need ~2k
REWRITE_TIMEOUT = 3.0    # seconds; Hermes gives the whole prefetch 8 s
PICK_TIMEOUT = 4.0
CANDIDATE_CHARS = 400    # each candidate's text is cut to this for the picker

REWRITE_PROMPT = (
    f"You turn {OWNER_NAME}'s latest chat message into a search query for a personal memory database about "
    f"{OWNER_NAME}, the person writing the messages (their facts, preferences, places, people, plans and past "
    f"conversations with their assistant {ASSISTANT_NAME}). The latest message decides the topic. If it is a "
    f"follow-up, resolve what it refers to from {ASSISTANT_NAME}'s last reply; use the earlier exchanges only when "
    "the latest message clearly refers back to them. "
    "Output one line: a standalone search query of at most 25 words naming the concrete topic and entities, "
    "in the language of the latest message. No explanation, no label."
)
PICK_PROMPT = (
    f"You select memories for {OWNER_NAME}'s assistant {ASSISTANT_NAME}. Given {OWNER_NAME}'s message (with its "
    f"meaning in context) and numbered memories from their personal memory database, return the numbers of the "
    f"memories that help to answer or handle the message, most useful first, at most {PICK_MAX}. Return only a "
    "JSON list of numbers, e.g. [4, 1, 9]. Return [] only if none of them helps."
)

# Rows of state.db that are not conversation: Hermes' failure notice, compaction carriers.
_SKIP_PREFIXES = ("Your request was not processed", "[CONTEXT COMPACTION", "[PRIOR CONTEXT")
_GATEWAY_PREAMBLE = "Do not guess a reply destination when these fields are insufficient.\n\n"
_LABEL_RE = re.compile(r"^\s*(search query|query|suchanfrage|suche)\s*:\s*", re.I)

logger = logging.getLogger("hindsight.qwen_pick")


def model_loaded() -> bool:
    """False while the sleep controller has the model unloaded or loading (~45 s): the rewrite and pick would only run
    into their timeouts, so the search-order results are used directly. True if there is no gate."""
    try:
        with urllib.request.urlopen(GATE_URL, timeout=0.5) as resp:
            return json.load(resp).get("state") == "up"
    except Exception:  # noqa: BLE001
        return True


def _chat(system: str, user: str, max_tokens: int, timeout: float) -> str:
    body = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "temperature": 0,
        "chat_template_kwargs": {"enable_thinking": False},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }
    req = urllib.request.Request(
        LLM_URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return (json.load(resp)["choices"][0]["message"]["content"] or "").strip()


def recent_exchanges(db_path: str, session_id: str, current: str, until_id: int | None = None) -> list:
    """[(speaker, text), ...] oldest first: the owner's last HISTORY_EXCHANGES messages before the
    current one and the assistant's replies to them. *until_id* (tests only) reads the chat as of that row."""
    if not session_id:
        return []
    sql = (
        "select role, content from messages where session_id=? and role in ('user','assistant') "
        "and content is not null and content != ''"
        + (" and id<=?" if until_id else "")
        + " order by timestamp desc, id desc limit 60"
    )
    try:
        with closing(sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.0)) as db:
            rows = db.execute(sql, (session_id, until_id) if until_id else (session_id,)).fetchall()
    except Exception as exc:
        logger.debug("history unavailable: %s", exc)
        return []
    out: list = []
    for role, content in reversed(rows):
        if not isinstance(content, str):
            continue
        text = content.split(_GATEWAY_PREAMBLE)[-1].strip()
        if not text or text.startswith(_SKIP_PREFIXES) or (out and out[-1][1] == text):
            continue
        out.append((OWNER_NAME if role == "user" else ASSISTANT_NAME, text))
    # Hermes may already have stored the current message.
    if out and out[-1][0] == OWNER_NAME and out[-1][1] == current.strip():
        out.pop()
    starts = [i for i, (who, _) in enumerate(out) if who == OWNER_NAME]
    return out[starts[-HISTORY_EXCHANGES]:] if len(starts) >= HISTORY_EXCHANGES else out


def rewrite(message: str, history: list) -> str:
    """Standalone search query for *message*; "" if the model call fails."""
    last_reply = history[-1][1] if history and history[-1][0] == ASSISTANT_NAME else ""
    earlier = history[:-1] if last_reply else history
    user = (
        "Earlier exchanges (oldest first):\n"
        + ("\n".join(f"{who}: {text[:600]}" for who, text in earlier) or "(none)")
        + f"\n\n{ASSISTANT_NAME}'s last reply:\n{last_reply[:1500] or '(none)'}"
        + f"\n\nLatest message from {OWNER_NAME}:\n{message}"
    )
    try:
        out = _chat(REWRITE_PROMPT, user, 80, REWRITE_TIMEOUT)
    except Exception as exc:
        logger.warning("qwen_pick: rewrite failed, searching the message alone: %s", exc)
        return ""
    line = next((l for l in out.splitlines() if l.strip()), "")
    return _LABEL_RE.sub("", line).strip().strip('"').strip()[:300]


def pick(message: str, meaning: str, candidates: list) -> tuple[list, str]:
    """(chosen results, how): Qwen4's choice from *candidates*, else the first FALLBACK."""
    if not candidates:
        return [], "no candidates"
    listing = "\n".join(f"[{i}] {c.text[:CANDIDATE_CHARS]}" for i, c in enumerate(candidates, 1))
    user = f"Message: {message}\nMeaning in context: {meaning}\n\nMemories:\n{listing}"
    try:
        out = _chat(PICK_PROMPT, user, 160, PICK_TIMEOUT)
    except Exception as exc:
        logger.warning("qwen_pick: pick failed, using search order: %s", exc)
        return candidates[:FALLBACK], "pick failed"
    m = re.search(r"\[[\d,\s]*\]", out)
    numbers = json.loads(m.group(0)) if m else []
    chosen, seen = [], set()
    for n in numbers:
        if 1 <= n <= len(candidates) and n not in seen:
            seen.add(n)
            chosen.append(candidates[n - 1])
    if not chosen:
        return candidates[:FALLBACK], "empty pick"
    return chosen[:PICK_MAX], "picked"


def install(mod) -> None:
    """Patch the plugin module *mod* (hermes' hindsight plugin) in place."""
    cls = mod.HindsightMemoryProvider
    if getattr(cls, "_qwen_pick_installed", False):
        return
    global logger
    logger = logging.getLogger(f"{mod.__name__}.qwen_pick")
    db_path = os.path.join(os.environ.get("HERMES_HOME", "/opt/data"), "state.db")
    original_do_recall = cls._do_recall

    def candidates(self, query: str) -> list:
        """Like the plugin's _recall for the primary bank, with room for CANDIDATES results."""
        kwargs: dict = {"query": query, "budget": self._budget, "max_tokens": RECALL_MAX_TOKENS}
        if self._recall_exclude_tags:
            groups: list = [{"not": {"tags": self._recall_exclude_tags, "match": "any_strict"}}]
            if self._recall_tags:
                groups.insert(0, {"tags": self._recall_tags, "match": self._recall_tags_match})
            kwargs["tag_groups"] = groups
        elif self._recall_tags:
            kwargs.update(tags=self._recall_tags, tags_match=self._recall_tags_match)
        if self._recall_types:
            kwargs["types"] = self._recall_types
        if self._recall_min_scores:
            kwargs["min_scores"] = self._recall_min_scores
        try:
            resp = self._run_hindsight_operation(lambda c: c.arecall(bank_id=self._bank_id, **kwargs))
        except Exception as exc:
            if mod._bank_not_written_yet(exc):
                return []
            raise
        results = resp.results or []
        if self._recall_min_scores:
            results = [r for r in results if mod._clears_min_scores(r, self._recall_min_scores)]
        return [r for r in results if getattr(r, "text", None)][:CANDIDATES]

    def _do_recall(self, query: str, _until_id: int | None = None) -> tuple[str, int]:
        if self._prefetch_method == "reflect":
            return original_do_recall(self, query)
        query = mod._strip_query_lines(query, self._recall_query_strip_patterns)
        if self._recall_max_input_chars:
            query = query[: self._recall_max_input_chars]
        try:
            t0 = time.monotonic()
            loaded = model_loaded()
            history = recent_exchanges(db_path, self._session_id, query, _until_id) if loaded else []
            rewritten = rewrite(query, history) if loaded else ""
            t1 = time.monotonic()
            found = candidates(self, f"{query}\n{rewritten}" if rewritten else query)
            t2 = time.monotonic()
            chosen, how = pick(query, rewritten or query, found) if loaded else (found[:FALLBACK], "model cold, search order")
            t3 = time.monotonic()
            logger.info(
                "qwen_pick: %s, %d of %d memories in %.2fs (rewrite %.2fs with %d history msgs, recall %.2fs, pick %.2fs)",
                how, len(chosen), len(found), t3 - t0, t1 - t0, len(history), t2 - t1, t3 - t2,
            )
            logger.debug("qwen_pick: rewrite %r", rewritten)
            tz = mod._hermes_now().tzinfo
            return "\n".join(f"- {mod._format_memory(r, tz)}" for r in chosen), len(chosen)
        except Exception as e:
            logger.warning("Hindsight recall failed: %s", e, exc_info=True)
            return mod._RECALL_FAILED_NOTE, 0

    def _tool_recall(self, args: dict) -> str:
        query = args["query"]
        found = candidates(self, query)
        chosen, how = pick(query, query, found) if model_loaded() else (found[:FALLBACK], "model cold, search order")
        logger.info("qwen_pick tool: %s, %d memories", how, len(chosen))
        tz = mod._hermes_now().tzinfo
        return (
            "\n".join(f"{i}. {mod._format_memory(r, tz)}" for i, r in enumerate(chosen, 1))
            or "No relevant memories found."
        )

    cls._do_recall = _do_recall
    cls._tool_recall = _tool_recall
    # handle_tool_call dispatches through this table, which holds the original function.
    required, _, failure = cls._TOOL_HANDLERS["hindsight_recall"]
    cls._TOOL_HANDLERS["hindsight_recall"] = (required, _tool_recall, failure)
    cls._qwen_pick_installed = True
    logger.info("qwen_pick installed: rewrite + one recall (top %d) + Qwen4 pick (max %d)", CANDIDATES, PICK_MAX)
