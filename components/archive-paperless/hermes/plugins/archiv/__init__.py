"""Archive mode: documents go from the chat straight into Paperless, without passing through the model.

  /archivan    start collecting (photos or PDFs; a photo may also come with "/archivan" as caption)
  /archivaus   split the photos into documents (segment.py: page by page in sending order, Qwen4 compares
               neighbouring pages where markers/numbers don't decide; blank pages dropped), upload each document
               to Paperless, report all of them in one message once they are filed and sorted
  /abbrechen   discard the collected pages
Each received page gets a 📄 reaction. The mode ends by itself after 30 min without pages.
Runs in the pre_gateway_dispatch hook (before Hermes' auth check), so it checks the sender itself against
SIGNAL_ALLOWED_USERS / *_ALLOWED_USERS. Paperless: PAPERLESS_URL + PAPERLESS_TOKEN (the agent's Paperless user: add/view only).
"""
from __future__ import annotations

import asyncio, json, logging, os, time, uuid
from pathlib import Path

import httpx

log = logging.getLogger("hermes_plugins.archiv")
IDLE = 30 * 60
WORK = Path("/opt/data/workspace/archiv")
START = {"/archivan", "archivan", "/archiv an", "archiv an"}
DONE = {"/archivaus", "archivaus", "/archiv aus", "archiv aus"}
CANCEL = {"/abbrechen", "abbrechen", "/cancel", "/stop"}
_state: dict[str, dict] = {}       # chat key -> {"pages": [path], "last": ts, "first_event": event}
_tasks: set = set()


_relay = {"t": 0.0, "on": False}


def _relay_active() -> bool:
    if time.time() - _relay["t"] > 2:
        try:
            import urllib.request
            with urllib.request.urlopen("http://host.docker.internal:8099/status", timeout=2) as r:
                _relay["on"] = bool(json.load(r).get("active"))
        except Exception:  # noqa: BLE001
            _relay["on"] = False
        _relay["t"] = time.time()
    return _relay["on"]


def _owners() -> set[str]:
    out = set()
    for k, v in os.environ.items():
        if k.endswith("_ALLOWED_USERS"):
            out |= {x.strip() for x in v.split(",") if x.strip()}
    return out


def _key(ev) -> str:
    s = ev.source
    return f"{getattr(s.platform, 'value', s.platform)}:{s.chat_id}"


def _adapter(gateway, ev):
    try:
        return gateway.adapters.get(ev.source.platform)
    except Exception:  # noqa: BLE001
        return None


async def _say(gateway, ev, text: str) -> None:
    a = _adapter(gateway, ev)
    if a:
        try:
            await a.send(ev.source.chat_id, text)
        except Exception as e:  # noqa: BLE001
            log.warning("archiv: reply failed: %s", e)


async def _react(gateway, ev, emoji: str) -> None:
    a = _adapter(gateway, ev)
    try:
        if a and hasattr(a, "send_reaction") and (t := a._extract_reaction_target(ev)):
            await a.send_reaction(ev.source.chat_id, emoji, *t)
    except Exception:  # noqa: BLE001
        pass


def _pages_of(ev) -> list[str]:
    out = []
    for p, t in zip(ev.media_urls or [], list(ev.media_types or []) + [""] * len(ev.media_urls or [])):
        ext = Path(p).suffix.lower()
        if ext in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".tif", ".tiff", ".pdf") or str(t).startswith(("image/", "application/pdf")):
            out.append(p)
    return out


def _build_pdf(pages: list[str], dst: Path) -> list[Path]:
    """Images -> one PDF (in order). PDFs are uploaded as they are. Returns the files to upload."""
    from PIL import Image, ImageOps
    imgs, files = [], []
    for p in pages:
        if p.lower().endswith(".pdf"):
            files.append(Path(p))
            continue
        im = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
        imgs.append(im)
    if imgs:
        imgs[0].save(dst, "PDF", save_all=True, append_images=imgs[1:], resolution=200.0, quality=92)
        files.insert(0, dst)
    return files


async def _task(c, url, hdr, task_id) -> dict:
    try:
        d = (await c.get(f"{url}/api/tasks/", headers=hdr, params={"task_id": task_id})).json()
    except Exception:  # noqa: BLE001
        return {}
    rows = d if isinstance(d, list) else d.get("results", []) if isinstance(d, dict) else []
    return next((r for r in rows if r.get("task_id") == task_id), {})


def _segmenter():
    import importlib.util
    spec = importlib.util.spec_from_file_location("hermes_plugins.archiv_segment", Path(__file__).with_name("segment.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def _split(pages: list[str], msgs: list[int]) -> tuple[list[list[str]], int]:
    """-> (documents as page path lists, blank pages dropped). Images only; falls back to one document."""
    if len(pages) < 2:
        return [pages], 0
    try:
        docs, desc = _segmenter().segment(pages, msgs or None)
        kept = {i for d in docs for i in d}
        return [[pages[i] for i in d] for d in docs], len(pages) - len(kept)
    except Exception as e:  # noqa: BLE001 - never lose pages: one document then
        log.warning("archiv: splitting failed, one document: %s: %s", type(e).__name__, e)
        return [pages], 0


async def _names(c, url, hdr, d: dict) -> dict:
    out = {}
    for kind, ids in (("correspondents", [d.get("correspondent")]), ("document_types", [d.get("document_type")]),
                      ("tags", d.get("tags") or [])):
        out[kind] = []
        for i in ids:
            if i:
                try:
                    out[kind].append((await c.get(f"{url}/api/{kind}/{i}/", headers=hdr)).json().get("name", "?"))
                except Exception:  # noqa: BLE001
                    out[kind].append("?")
    return out


DONE_TAG, CHECK_TAG, FAIL_TAG = "KI geprüft", "Bitte prüfen", "KI-Fehler"   # set by the archivki service


async def _upload_and_report(gateway, ev, pages: list[str], msgs: list[int] | None = None) -> None:
    url, tok = os.environ.get("PAPERLESS_URL", "").rstrip("/"), os.environ.get("PAPERLESS_TOKEN", "")
    if not url or not tok:
        return await _say(gateway, ev, "⚠️ Archiv: Paperless ist nicht eingerichtet (PAPERLESS_URL/TOKEN fehlen).")
    WORK.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H%M%S")
    msgs = msgs if msgs and len(msgs) == len(pages) else list(range(len(pages)))
    pdfs = [Path(p) for p in pages if p.lower().endswith(".pdf")]
    imgs = [(p, m) for p, m in zip(pages, msgs) if not p.lower().endswith(".pdf")]
    groups, blank = await asyncio.to_thread(_split, [p for p, _ in imgs], [m for _, m in imgs]) if imgs else ([], 0)
    files: list[tuple[Path, int]] = []
    try:
        for n, g in enumerate(groups, 1):
            built = await asyncio.to_thread(_build_pdf, g, WORK / f"scan_{stamp}_{n:02d}.pdf")
            files += [(f, len(g)) for f in built]
    except Exception as e:  # noqa: BLE001
        return await _say(gateway, ev, f"⚠️ Archiv: Konnte die Seiten nicht zu PDFs machen ({type(e).__name__}). Bitte als JPG/PNG oder PDF schicken.")
    files += [(f, 0) for f in pdfs]
    if len(files) > 1:
        await _say(gateway, ev, f"🔎 Erkannt: {len(files)} Dokumente"
                                + (f" ({blank} leere Seite{'n' if blank != 1 else ''} weggelassen)" if blank else "")
                                + ". Paperless liest und sortiert sie jetzt.")
    hdr = {"Authorization": f"Token {tok}"}
    async with httpx.AsyncClient(timeout=120) as c:
        jobs = []                                     # [file, pages, task_id, doc_id, status, note]
        for f, n in files:
            try:
                with open(f, "rb") as fh:
                    r = await c.post(f"{url}/api/documents/post_document/", headers=hdr,
                                     files={"document": (f.name if f.parent == WORK else f"scan_{stamp}.pdf", fh, "application/pdf")})
                r.raise_for_status()
                jobs.append([f, n, r.json() if isinstance(r.json(), str) else r.json().get("task_id"), None, "pending", ""])
            except Exception as e:  # noqa: BLE001
                jobs.append([f, n, None, None, "upload", type(e).__name__])
        # Paperless works through documents one by one: allow ~2 min per document, at least 30 min per phase
        rounds = max(360, 24 * len(jobs))
        # 1) wait for OCR/consumption of every document
        for _ in range(rounds):
            open_jobs = [j for j in jobs if j[2] and j[4] not in ("success", "failure", "revoked")]
            if not open_jobs:
                break
            await asyncio.sleep(5)
            for j in open_jobs:
                t = await _task(c, url, hdr, j[2])
                if not t:
                    continue
                j[4], j[5] = str(t.get("status", j[4])).lower(), t.get("result_data") or t.get("result") or ""
                ids = t.get("related_document_ids") or ([t["related_document"]] if t.get("related_document") else [])
                j[3] = ids[0] if ids else (j[5].get("document_id") if isinstance(j[5], dict) else None)
        done_ids = {j[3] for j in jobs if j[4] == "success" and j[3]}
        # 2) wait for archivki (PaddleOCR + Qwen4 read and file every page; ~0.5-1 min per page): it tags each
        #    document "KI geprüft" when done, "KI-Fehler" when it gave up
        marks = {}
        try:
            for name in (DONE_TAG, CHECK_TAG, FAIL_TAG):
                rs = (await c.get(f"{url}/api/tags/", headers=hdr, params={"name__iexact": name})).json().get("results", [])
                if rs:
                    marks[name] = rs[0]["id"]
        except Exception:  # noqa: BLE001
            pass
        total = sum(n or 1 for _, n, *_ in jobs)
        for _ in range(max(360, total * 24 + 360) if marks else 0):
            busy = 0
            for i in done_ids:
                try:
                    tags = set((await c.get(f"{url}/api/documents/{i}/", headers=hdr, params={"fields": "tags"})).json().get("tags", []))
                except Exception:  # noqa: BLE001
                    tags = set()
                busy += not (tags & {marks.get(DONE_TAG), marks.get(FAIL_TAG)} - {None})
            if not busy:
                break
            await asyncio.sleep(10)
        lines, ok = [], 0
        for f, n, task_id, doc_id, status, note in jobs:
            pages_txt = f", {n} S." if n else ""
            if status == "success" and doc_id:
                try:
                    d = (await c.get(f"{url}/api/documents/{doc_id}/", headers=hdr, params={"full_perms": "false"})).json()
                    nm = await _names(c, url, hdr, d)
                    flag = "⚠️ bitte prüfen: " if CHECK_TAG in nm["tags"] or FAIL_TAG in nm["tags"] else ""
                    shown = [x for x in nm["tags"] if x not in (DONE_TAG, CHECK_TAG, FAIL_TAG)]
                    pending = DONE_TAG not in nm["tags"] and FAIL_TAG not in nm["tags"]
                    lines.append(f"• {flag}{d.get('title')} — {', '.join(nm['correspondents']) or '–'} · "
                                 f"{', '.join(nm['document_types']) or '–'} · {d.get('created') or '–'}"
                                 + (f" · {', '.join(shown)}" if shown else "") + f" (Nr. {doc_id}{pages_txt})"
                                 + (" – wird noch gelesen" if pending else ""))
                    ok += 1
                except Exception:  # noqa: BLE001
                    lines.append(f"• Paperless-Nr. {doc_id}{pages_txt}")
                    ok += 1
            elif "duplicate" in str(note).lower():
                lines.append(f"• ℹ️ schon im Archiv (Duplikat){pages_txt}")
            elif status == "upload":
                lines.append(f"• ⚠️ Hochladen fehlgeschlagen ({note}), Datei liegt in {WORK}")
                continue
            elif status == "failure":
                lines.append(f"• ⚠️ Paperless konnte ein Dokument nicht verarbeiten: {str(note)[:120]}")
            else:
                lines.append(f"• ⏳ noch in Arbeit, landet trotzdem im Archiv{pages_txt}")
            if f.parent == WORK:
                f.unlink(missing_ok=True)
        head = (f"✅ Archiviert: {ok} Dokument{'e' if ok != 1 else ''}" if ok else "⚠️ Archiv: nichts neu abgelegt")
        await _say(gateway, ev, head + "\n" + "\n".join(lines))


async def on_dispatch(event=None, gateway=None, **_):
    ev = event
    try:
        if ev is None or getattr(ev, "source", None) is None:
            return None
        sender = {ev.source.user_id, getattr(ev.source, "user_id_alt", None)} - {None, ""}
        if _relay_active():                                 # a Claude relay session owns the chat
            return None
        if not sender & _owners() or getattr(ev.source, "chat_type", "dm") != "dm":
            return None
        key, text = _key(ev), (ev.text or "").strip()
        low = " ".join(text.lower().split())
        word = low if low in START | DONE | CANCEL else (low.split()[0] if low else "")
        st = _state.get(key)
        if st and time.time() - st["last"] > IDLE:
            _state.pop(key, None); st = None
        pages = _pages_of(ev)

        if word in START:
            _state[key] = st = st or {"pages": [], "msgs": [], "n": 0, "last": time.time()}
            if pages:
                st["pages"] += pages; st["msgs"] += [st["n"]] * len(pages); st["n"] += 1; st["last"] = time.time()
                await _react(gateway, ev, "📄")
            await _say(gateway, ev, "🗂️ Archiv-Modus an. Schick mir die Seiten als Fotos (oder ein PDF), "
                                    "der Reihe nach. Dann /archivaus – oder /abbrechen."
                                    + (f"\n{len(st['pages'])} Seite(n) schon da." if st["pages"] else ""))
            return {"action": "skip", "reason": "archiv: start"}
        if not st:
            return None                                     # not in archive mode: normal agent turn
        if pages:
            st["pages"] += pages; st["msgs"] += [st["n"]] * len(pages); st["n"] += 1; st["last"] = time.time()
            await _react(gateway, ev, "📄")
            return {"action": "skip", "reason": "archiv: page"}
        if word in CANCEL:
            _state.pop(key, None)
            await _say(gateway, ev, f"🗑️ Archiv-Modus beendet, {len(st['pages'])} Seite(n) verworfen.")
            return {"action": "skip", "reason": "archiv: cancel"}
        if word in DONE:
            _state.pop(key, None)
            if not st["pages"]:
                await _say(gateway, ev, "Keine Seiten erhalten – Archiv-Modus beendet.")
            else:
                n = len(st["pages"])
                await _say(gateway, ev, f"📥 {n} Seite(n) erhalten. Ich sortiere sie in einzelne Dokumente und lege sie in "
                                        "Paperless ab. Ich melde mich, wenn alles eingeordnet ist"
                                        + (f" (bei {n} Seiten etwa {max(10, n // 2)}–{max(20, n)} Min)." if n > 6 else " (ca. 1–3 Min)."))
                t = asyncio.create_task(_upload_and_report(gateway, ev, list(st["pages"]), list(st.get("msgs") or [])))
                _tasks.add(t); t.add_done_callback(_tasks.discard)
            return {"action": "skip", "reason": "archiv: done"}
        return None                                         # other text while collecting: normal agent turn
    except Exception as e:  # noqa: BLE001 - never break the chat
        log.warning("archiv hook failed: %s: %s", type(e).__name__, e)
        return None


def register(ctx):
    ctx.register_hook("pre_gateway_dispatch", on_dispatch)
