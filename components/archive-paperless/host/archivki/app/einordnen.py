"""Qwen4 files a document: title, sender, kind, date, tags - from page 1's image and the corrected text.
Every answer is checked against the text before it is used (a date or sender that isn't in the document is dropped).
"""
from __future__ import annotations

import datetime as dt, json, re, unicodedata

import httpx
from PIL import Image

import lesen

FILE_PROMPT = (
    "Ordne dieses Dokument für ein privates Papierarchiv ein. Du siehst die erste Seite als Bild und den "
    "korrigierten Text aller Seiten.\n"
    "Antworte nur mit JSON:\n"
    '{{"titel": "kurzer, aussagekräftiger deutscher Titel (max. 12 Wörter, mit Zeitraum/Nummer wenn hilfreich)", '
    '"absender": "Firma/Behörde/Person, die das Dokument ausgestellt hat: nur der Name der Organisation, ohne '
    'Abteilung, Filiale, Adresse oder Zusatz (z. B. \'Finanzamt Musterstadt\', \'Deutsche Bahn\'); null wenn unklar", '
    '"art": "genau eine aus der Liste oder null", '
    '"datum": "Ausstellungsdatum des Dokuments JJJJ-MM-TT (Briefdatum/Rechnungsdatum/erstellt am, nicht '
    'Leistungszeitraum oder Fälligkeit); null wenn keins", '
    '"tags": ["0 bis 3 aus der Liste"]}}\n'
    "Regeln: Der Empfänger ist nie der Absender ({empf} sind Empfänger/Halter). Nur Werte, die im Dokument "
    "stehen; nichts erfinden.\n"
    "Arten: {arten}\nTags: {tags}\n"
    "Bekannte Absender (wenn es einer davon ist, genau diese Schreibweise): {korr}\n\n"
    "Text:\n<<<\n{text}\n>>>"
)

_MONTHS = {m: i for i, ms in enumerate([
    ("jan", "januar", "january", "jänner"), ("feb", "februar", "february"), ("mär", "mar", "märz", "maerz", "march"),
    ("apr", "april"), ("mai", "may"), ("jun", "juni", "june"), ("jul", "juli", "july"), ("aug", "august"),
    ("sep", "sept", "september"), ("okt", "oct", "oktober", "october"), ("nov", "november"),
    ("dez", "dec", "dezember", "december")], 1) for m in ms}


def _y(s: str) -> int:
    y = int(s)
    return y + 2000 if y < 100 and y < 70 else (y + 1900 if y < 100 else y)


def dates_in(text: str) -> set[dt.date]:
    """Every date written in the text, in the usual German/English/ISO spellings."""
    out: set[dt.date] = set()
    def add(y, m, d):
        try:
            out.add(dt.date(_y(y) if isinstance(y, str) else y, int(m), int(d)))
        except ValueError:
            pass
    for d, m, y in re.findall(r"\b(\d{1,2})\s*[./-]\s*(\d{1,2})\s*[./-]\s*(\d{4}|\d{2})\b", text):
        add(y, m, d)
    for y, m, d in re.findall(r"\b(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})\b", text):
        add(y, m, d)
    for d, mon, y in re.findall(r"\b(\d{1,2})\.?\s*[-\s]?([A-Za-zÄÖÜäöü]{3,9})\.?[-\s,]*(\d{4}|\d{2})\b", text):
        if mon.lower() in _MONTHS:
            add(y, _MONTHS[mon.lower()], d)
    for mon, d, y in re.findall(r"\b([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\b", text):
        if mon.lower() in _MONTHS:
            add(y, _MONTHS[mon.lower()], d)
    return out


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", name.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\b(gmbh|ag|kg|se|co|mbh|ug|e\.?v|inc|ltd|llc|haftungsbeschrankt)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _in_text(name: str, text: str) -> bool:
    t = norm(text)
    words = [w for w in norm(name).split() if len(w) >= 3]
    return bool(words) and any(re.search(rf"\b{re.escape(w)}", t) for w in words)


def classify(client: httpx.Client, page1: Image.Image, text: str, *, types: list[str], tags: list[str],
             correspondents: list[str], recipients: list[str]) -> tuple[dict, list[str]]:
    """-> (checked values: title, correspondent, document_type, created, tags; notes on what was dropped)."""
    prompt = FILE_PROMPT.format(empf=", ".join(recipients) or "-", arten=", ".join(types), tags=", ".join(tags),
                                korr="; ".join(correspondents) or "-", text=text[:24000])
    img = lesen.strips(page1)[0] if page1.size[0] * page1.size[1] <= lesen.STRIP_PIXELS else _one_mp(page1)
    content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + img}}]
    try:
        raw = lesen.chat(client, content, 12000, think="low", temperature=0.2)
    except ValueError:                                       # reasoning ran too long: answer directly
        raw = lesen.chat(client, content, 3000, think="off")
    m = re.search(r"\{.*\}", raw, re.S)
    a = json.loads(m.group(0)) if m else {}
    out: dict = {}
    notes: list[str] = []

    title = re.sub(r"\s+", " ", str(a.get("titel") or "")).strip()[:128]
    if title:
        out["title"] = title

    who = str(a.get("absender") or "").strip()
    if who and any(norm(who) == norm(r) or norm(r) in norm(who) for r in recipients):
        notes.append(f"Absender „{who}“ ist ein Empfänger – verworfen")
        who = ""
    if who:
        known = next((c for c in correspondents if norm(c) == norm(who)), None) or next(
            (c for c in correspondents if min(len(norm(c)), len(norm(who))) >= 4 and (norm(c) in norm(who) or norm(who) in norm(c))), None)
        if known:
            out["correspondent"] = known
        elif _in_text(who, text):
            out["correspondent"] = who
        else:
            notes.append(f"Absender „{who}“ steht nicht im Text – verworfen")

    art = str(a.get("art") or "").strip().lower()
    hit = next((t for t in types if t.lower() == art), None)
    if hit:
        out["document_type"] = hit

    try:
        d = dt.date.fromisoformat(str(a.get("datum") or "")[:10])
    except ValueError:
        d = None
    if d and d in dates_in(text):
        out["created"] = d.isoformat()
    elif d:
        notes.append(f"Datum {d} steht nicht im Text – verworfen")

    out["tags"] = [t for t in tags if t.lower() in {str(x).strip().lower() for x in (a.get("tags") or [])}][:3]
    return out, notes


def _one_mp(im: Image.Image) -> str:
    import base64, io, math
    im = im.convert("RGB")
    f = math.sqrt(lesen.STRIP_PIXELS / (im.size[0] * im.size[1]))
    im = im.resize((int(im.size[0] * f), int(im.size[1] * f)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()
