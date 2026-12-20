"""Read one page: PaddleOCR text + the page image -> Qwen4 writes the corrected transcription.

Qwen4's server caps each image at ~1 MP, so a page is cut into overlapping horizontal strips (each <= 0.95 MP)
and sent together: Qwen sees the page at up to ~3 MP. PaddleOCR reads the full-resolution photo.
"""
from __future__ import annotations

import base64, io, math, os, re

import httpx
from PIL import Image

LLM = os.environ.get("ARCHIVKI_LLM_URL", "http://host.docker.internal:8000/v1").rstrip("/")
MODEL = os.environ.get("ARCHIVKI_LLM_MODEL", "qwen4")
STRIP_PIXELS = 950_000          # below the server's 1 MP cap
PAGE_PIXELS = 2_900_000         # Qwen sees at most ~3 strips per page

READ_PROMPT = (
    "Du bekommst das Foto EINER Dokumentseite (in {n} überlappenden Streifen von oben nach unten) und den Text, "
    "den eine OCR-Software daraus gelesen hat. Die OCR ist meist zeichengenau, verwechselt aber manchmal "
    "Buchstaben/Ziffern und bringt mehrspaltige Bereiche durcheinander.\n"
    "Schreibe den vollständigen Text der Seite in Lesereihenfolge ab:\n"
    "- Prüfe jedes Wort und jede Zahl am Bild und korrigiere OCR-Fehler. Beträge, Daten, IBAN, Kunden-, "
    "Vertrags- und Rechnungsnummern müssen exakt stimmen.\n"
    "- Nichts hinzuerfinden, nichts zusammenfassen, nichts weglassen. Was im Bild unlesbar ist, als [?] markieren.\n"
    "- Überlappende Streifen: Zeilen, die in zwei Streifen zu sehen sind, nur einmal abschreiben.\n"
    "- Tabellen zeilenweise, Spalten mit \" | \" getrennt. Kein Markdown-Fettdruck, keine Erklärungen.\n"
    "- Text, der nicht zum Dokument gehört (Tastatur, Tisch, andere Blätter am Bildrand), weglassen.\n\n"
    "OCR-Text:\n<<<\n{ocr}\n>>>\n\nAbschrift:"
)


def strips(im: Image.Image) -> list[str]:
    """-> base64 JPEGs of overlapping horizontal strips covering the page."""
    im = im.convert("RGB")
    w, h = im.size
    scale = min(1.0, math.sqrt(PAGE_PIXELS / (w * h)))
    if scale < 1.0:
        im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
        w, h = im.size
    n = max(1, math.ceil(w * h / STRIP_PIXELS))
    if n == 1:
        cuts = [(0, h)]
    else:
        ov = int(h * 0.04)                                   # 4 % overlap so no line is cut in half
        step = (h - ov) / n
        cuts = [(int(i * step), min(h, int(i * step + step + ov))) for i in range(n)]
    out = []
    for top, bottom in cuts:
        part = im.crop((0, top, w, bottom))
        if part.size[0] * part.size[1] > STRIP_PIXELS * 1.05:
            f = math.sqrt(STRIP_PIXELS / (part.size[0] * part.size[1]))
            part = part.resize((int(part.size[0] * f), int(part.size[1] * f)), Image.LANCZOS)
        buf = io.BytesIO()
        part.save(buf, "JPEG", quality=90)
        out.append(base64.b64encode(buf.getvalue()).decode())
    return out


def chat(client: httpx.Client, content, max_tokens: int, think: str = "off", temperature: float = 0.0) -> str:
    body = {"model": MODEL, "messages": [{"role": "user", "content": content}], "max_tokens": max_tokens,
            "temperature": temperature, "top_p": 0.9 if temperature else 1.0}
    if think == "off":
        body["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        body["reasoning_effort"] = think
    r = client.post(f"{LLM}/chat/completions", json=body)
    r.raise_for_status()
    ch = r.json()["choices"][0]
    if ch.get("finish_reason") == "length":
        raise ValueError("answer cut off")
    return ch["message"]["content"] or ""


def looping(text: str) -> bool:
    """A degenerate answer: one line repeated many times."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return any(lines.count(l) > 8 for l in set(lines) if len(l) > 3)


_REFUSAL = re.compile(r"KI-Sprachmodell|Sprachmodell|kann (?:keine|die) Bilder|keine Bilder (?:sehen|analysieren)|"
                      r"as an AI|I (?:can't|cannot) (?:see|view)|nicht (?:sehen|erkennen|lesen) kann", re.I)


ILLEGIBLE = "[Seite nicht lesbar – Foto unscharf oder abgeschnitten]"
_ILLEGIBLE = re.compile(r"illegible|cannot be transcribed|not legible|unleserlich|nicht lesbar|nicht entzifferbar|"
                        r"zu unscharf|extremely blurry", re.I)


def unusable(text: str, ocr: str) -> str | None:
    """Why a transcription can't be used, or None."""
    if not text:
        return "empty"
    if _REFUSAL.search(text[:400]) and not _REFUSAL.search(ocr):
        return "refusal"
    if looping(text):
        return "looping"
    if len(ocr) > 300 and len(text) < 0.3 * len(ocr):
        return "too short"
    return None


def transcribe(client: httpx.Client, im: Image.Image, ocr: str, temps=(0.0, 0.3, 0.5)) -> str:
    parts = strips(im)
    content = [{"type": "text", "text": READ_PROMPT.format(n=len(parts), ocr=ocr.strip() or "(nichts erkannt)")}]
    content += [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b}} for b in parts]
    last = None
    for temp in temps:
        try:
            text = chat(client, content, 8000, temperature=temp).strip()
        except ValueError as e:                              # cut off: try again
            last = e
            continue
        text = re.sub(r"^```\w*\n|\n```$", "", text).strip()
        if len(text) < 400 and _ILLEGIBLE.search(text):
            return ILLEGIBLE                                 # Qwen says it can't read the photo: say so, in German
        why = unusable(text, ocr)
        if why is None:
            return text
        last = ValueError(why)
    raise last or ValueError("no transcription")


_NUM = re.compile(r"\d[\d.,/:\-]*\d|\d")


def numbers(text: str) -> list[str]:
    return [re.sub(r"[^\d]", "", m) for m in _NUM.findall(text) if len(re.sub(r"[^\d]", "", m)) >= 3]


def agreement(ocr: str, qwen: str) -> tuple[float, float]:
    """(share of Qwen's numbers that the OCR also read, share of the OCR's numbers that Qwen kept).
    Digits only, so formatting differences don't count. Both near 1.0: the two readers agree."""
    a, b = numbers(ocr), numbers(qwen)
    sa, sb = set(a), set(b)
    if len(sa | sb) < 3:                                     # (almost) no numbers on the page: compare the words
        import difflib
        def words(s):
            return " ".join(re.findall(r"[a-zäöüß]{3,}", s.lower()))
        r = difflib.SequenceMatcher(None, words(ocr), words(qwen)).ratio() if (words(ocr) or words(qwen)) else 1.0
        r = 1.0 if r >= 0.6 else round(r, 3)
        return r, r
    q_in_o = sum(1 for x in b if x in sa or any(x in y or y in x for y in sa if min(len(x), len(y)) >= 4)) / max(1, len(b))
    o_in_q = sum(1 for x in a if x in sb or any(x in y or y in x for y in sb if min(len(x), len(y)) >= 4)) / max(1, len(a))
    return round(q_in_o, 3), round(o_in_q, 3)
