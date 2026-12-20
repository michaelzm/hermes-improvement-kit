"""Split a stack of photographed pages into separate documents, with the local Qwen4 (vision).

1. Each page photo (downscaled to <= 1 MP) gets a short note: blank?, sender, kind, date, reference number,
   page marker ("3/5"), heading.
2. Pages are taken in the order they were sent (a folder is photographed sheet by sheet): each page either
   continues the current document or starts a new one. Page markers (2/5 after 1/5, 1/3 starts) and equal
   reference numbers decide where they can; otherwise Qwen4 compares the last page and the new page side by side.
3. Blank pages are dropped; a page with "k von N" photographed out of order rejoins its document; pages are
   ordered by their markers. Any failure keeps pages together (never loses one).

Used by the archive plugin on /archivaus. No network beyond the local model endpoint.
"""
from __future__ import annotations

import base64, io, json, logging, os, re
from concurrent.futures import ThreadPoolExecutor

import httpx

log = logging.getLogger("hermes_plugins.archiv.segment")
LLM = os.environ.get("ARCHIV_LLM_URL", "http://host.docker.internal:8000/v1").rstrip("/")
MODEL = os.environ.get("ARCHIV_LLM_MODEL", "qwen4")
MAX_SIDE = 1100          # ~0.9 MP for an A4 photo, below the server's 1 MP image cap

PAGE_PROMPT = (
    "Das ist das Foto einer einzelnen Seite aus einem Stapel Papierpost. Beschreibe sie knapp als JSON mit genau "
    "diesen Feldern:\n"
    '{"leer": true/false (true nur wenn praktisch kein Text, z. B. leere Rückseite), '
    '"anfang": true/false (true, wenn auf dieser Seite ein Dokument BEGINNT: Briefkopf/Logo mit Anschrift, '
    'Datum oder Betreff oben, Titelseite einer Rechnung/Abrechnung/eines Bescheids, ein eigener Beleg oder '
    'eine Quittung; false bei Folgeseiten: Seite 2 ff., fortgesetzte Tabellen, Erläuterungen, AGB, Rückseiten), '
    '"absender": "Firma/Behörde, die das Dokument ausgestellt hat (Briefkopf/Logo), sonst null", '
    '"art": "z. B. Rechnung, Bescheid, Vertrag, Abrechnung, Kontoauszug, Beleg, Information", '
    '"datum": "Datum des Dokuments JJJJ-MM-TT oder null", '
    '"nummer": "Rechnungs-/Vertrags-/Kunden-/Aktenzeichen, das auf der Seite steht, sonst null", '
    '"seite": "Seitenangabe wie 2/5 oder Seite 2 von 5, sonst null", '
    '"ueberschrift": "Betreff oder Überschrift, max. 8 Wörter"}\n'
    "Nur das JSON, keine Erklärung."
)

def _img_b64(path: str, side: int = MAX_SIDE) -> str:
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    im.thumbnail((side, side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def _json(text: str):
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def _chat(client: httpx.Client, content, max_tokens: int, think: bool = False) -> str:
    body = {"model": MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": max_tokens}
    if think:   # a short reasoning pass for the grouping; Qwen4 efforts: off | low | high | xhigh
        body.update(reasoning_effort="low", temperature=0.3, top_p=0.9)   # steadier grouping between runs
    else:
        body.update(temperature=0, chat_template_kwargs={"enable_thinking": False})
    r = client.post(f"{LLM}/chat/completions", json=body)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def describe(client: httpx.Client, path: str) -> dict:
    try:
        out = _chat(client, [{"type": "text", "text": PAGE_PROMPT},
                             {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(path)}}], 220)
        d = _json(out)
        return d if isinstance(d, dict) else {}
    except Exception as e:  # noqa: BLE001 - one unreadable page must not stop the rest
        log.warning("archiv segment: page description failed: %s", type(e).__name__)
        return {}


_MARK = re.compile(r"(\d+)\s*(?:/|von|of)\s*(\d+)", re.I)


def _page_no(d: dict) -> int | None:
    s = str(d.get("seite") or "")
    m = _MARK.search(s) or re.search(r"(\d+)", s)
    return int(m.group(1)) if m else None


def _order(idx: list[int], desc: list[dict]) -> list[int]:
    """Pages by their markers ("3/5"); a page without one either fills the single gap in the numbering or stays
    behind the page it was photographed after. Ties keep the sending order."""
    nums = [_page_no(desc[i]) for i in idx]
    if not any(n is not None for n in nums):
        return idx
    present = {n for n in nums if n is not None}
    totals = [int(m.group(2)) for i in idx if (m := _MARK.search(str(desc[i].get("seite") or "")))]
    top = max(totals + list(present))
    missing = sorted(set(range(1, top + 1)) - present)
    blanks = [k for k, n in enumerate(nums) if n is None]
    keys: list[float] = []
    if blanks and len(missing) == len(blanks):
        fill = dict(zip(blanks, missing))
        keys = [float(n if n is not None else fill[k]) for k, n in enumerate(nums)]
    else:
        prev = 0.0
        for n in nums:
            prev = float(n) if n is not None else prev + 0.1
            keys.append(prev)
    return [i for _, _, i in sorted(zip(keys, range(len(idx)), idx))]


def _nr(d: dict) -> str:
    return re.sub(r"\D", "", str(d.get("nummer") or ""))


def _who(d: dict) -> str:
    """First word of the sender, case and punctuation ignored ("ACME-ENERGIE" == "Acme Energie")."""
    return (re.findall(r"[a-z0-9äöüß]+", str(d.get("absender") or "").lower()) or [""])[0]


SAME_PROMPT = (
    "Ich archiviere einen Stapel fotografierter Seiten der Reihe nach. Entscheide, ob die NEUE Seite noch zum "
    "aktuellen Dokument gehört (Folgeseite, Rückseite, Anlage oder Beiblatt desselben Schreibens) oder ein neues "
    "Dokument beginnt (neues Schreiben mit eigenem Briefkopf, Datum oder Betreff, andere Rechnung, anderer "
    "Absender). Mehrere Schreiben desselben Absenders mit verschiedenem Datum oder Betreff sind verschiedene "
    "Dokumente. Gleiches Layout, durchlaufende Seitenzählung oder fortgesetzte Tabellen sprechen für dasselbe "
    "Dokument, auch wenn das Logo auf jeder Seite steht. Ein weiteres Foto derselben Seite (Duplikat, anderer "
    "Winkel) gehört zum selben Dokument.\n"
    'Antworte nur mit JSON: {"gleiches_dokument": true oder false}\n\n'
)


def _same_day(a: str, b: str) -> bool:
    """Equal dates, also when day and month were read the wrong way round (08.12. vs 12.08.)."""
    a, b = str(a)[:10], str(b)[:10]
    return a == b or (len(a) == len(b) == 10 and a[:4] == b[:4] and a[5:7] == b[8:10] and a[8:10] == b[5:7])


def _same(client: httpx.Client, head: dict, last: dict, new: dict, same_msg: bool,
          last_img: str = "", new_img: str = "") -> bool:
    """Is `new` a continuation of the document that starts with `head` and currently ends with `last`?
    Page markers and reference numbers decide where they can; otherwise Qwen4 compares both photos."""
    m_last, m_new = _MARK.search(str(last.get("seite") or "")), _MARK.search(str(new.get("seite") or ""))
    if m_new and m_last and m_new.group(2) == m_last.group(2) and int(m_new.group(1)) == int(m_last.group(1)) + 1:
        return True                                        # 2/5 after 1/5
    nr_new, nr_doc = _nr(new), {x for x in (_nr(head), _nr(last)) if x}
    who_ok = _who(new) in (_who(head), _who(last), "")
    if len(nr_new) >= 5 and nr_new in nr_doc and who_ok:
        d_new, d_doc = new.get("datum"), {x for x in (head.get("datum"), last.get("datum")) if x}
        if d_new and d_doc and not any(_same_day(d_new, x) for x in d_doc):
            return False                                   # same contract, another letter (e.g. next year's)
        return True                                        # same reference number: page markers on photos are
                                                           # misread more often than numbers
    if len(nr_new) >= 7 and who_ok and any(len(x) == len(nr_new) and x != nr_new for x in nr_doc):
        return False                                       # same kind of number, another one (e.g. another unit)
    if m_new and int(m_new.group(1)) == 1 and int(m_new.group(2)) > 1:
        return False                                       # 1/3 starts a document
    if re.match(r"\s*(seite|blatt)\s*1\b", str(new.get("seite") or ""), re.I) and not m_new:
        return False
    text = (SAME_PROMPT + "Bild 1 = letzte Seite des aktuellen Dokuments, Bild 2 = NEUE Seite.\n"
            "Notiz zur ersten Seite des aktuellen Dokuments: " + json.dumps(head, ensure_ascii=False)
            + ("\n(Hinweis: beide Seiten kamen in derselben Chat-Nachricht.)" if same_msg else ""))
    content: list = [{"type": "text", "text": text}]
    for img in (last_img, new_img):
        if img:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + _img_b64(img, 900)}})
    votes: list[bool] = []
    for _ in range(3):                                   # majority of up to three readings: steadier boundaries
        try:
            votes.append(bool(_json(_chat(client, content, 3000, think=True)).get("gleiches_dokument")))
        except Exception as e:  # noqa: BLE001
            log.warning("archiv segment: same-document check failed: %s", type(e).__name__)
        if len(votes) >= 2 and votes[0] == votes[1]:
            break
    if not votes:
        return True                                      # undecidable: keep together (never loses a page)
    return votes.count(True) * 2 > len(votes) or (len(votes) == 2 and votes[-1])


def _rejoin(docs: list[list[int]], desc: list[dict]) -> list[list[int]]:
    """A document whose first page says "k von N" (k > 1) joins an earlier document with the same sender and
    total N that lacks page k: a page photographed out of order. Nothing else is merged across distance."""
    out: list[list[int]] = []
    for d in docs:
        m = _MARK.search(str(desc[d[0]].get("seite") or ""))
        home = None
        if m and int(m.group(1)) > 1:
            k, n = int(m.group(1)), m.group(2)
            for o in out:
                marks = [_MARK.search(str(desc[i].get("seite") or "")) for i in o]
                got = {int(x.group(1)) for x in marks if x and x.group(2) == n}
                if got and k not in got and _who(desc[o[0]]) == _who(desc[d[0]]):
                    home = o
                    break
        if home is not None:
            home.extend(d)
        else:
            out.append(list(d))
    return out


def segment(paths: list[str], msgs: list[int] | None = None, workers: int = 2) -> tuple[list[list[int]], list[dict]]:
    """-> (documents as lists of indexes into paths, page descriptors).
    Pages are taken in the order they were sent; each non-blank page either continues the current document or
    starts a new one (page markers / reference numbers decide where they can, else Qwen4). Blank pages are
    dropped, out-of-order pages with a "k von N" marker rejoin their document, pages are ordered by marker."""
    msgs = msgs or [0] * len(paths)
    with httpx.Client(timeout=180) as client:
        with ThreadPoolExecutor(workers) as ex:
            desc = list(ex.map(lambda p: describe(client, p), paths))
        docs: list[list[int]] = []
        for i, d in enumerate(desc):
            if d.get("leer") is True:
                continue
            if docs and _same(client, desc[docs[-1][0]], desc[docs[-1][-1]], d, msgs[i] == msgs[docs[-1][-1]],
                              paths[docs[-1][-1]], paths[i]):
                docs[-1].append(i)
            else:
                docs.append([i])
    docs = [_order(sorted(d), desc) for d in _rejoin(docs, desc) if d]
    if not docs:                                       # everything "blank": keep all pages as one document
        docs = [list(range(len(paths)))]
    return docs, desc
