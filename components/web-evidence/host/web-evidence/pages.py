"""From a web page to short sections that make sense on their own: whole sentences, with the heading they stand under."""
import html, io, json, logging, re
import trafilatura

for n in ("trafilatura", "pypdf", "htmldate", "courlan"): logging.getLogger(n).setLevel(logging.CRITICAL)

END = re.compile(r"[.!?](?:\[[^\]]{1,12}\]|[\"'\u201c\u201d\u00bb)])*\s+(?=[\"'\u201e\u201c\u00ab(]?[A-Z\u00c4\u00d6\u00dc0-9])")
SHORT = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|St|Prof|Nr|No|ca|bzw|Abs|Art|Jr|Sr|vs|Inc|usw|etc|bspw)|\b[A-Za-z]|\b\d{1,2})\.\s*$")


def _flat(x) -> list:
    if isinstance(x, list): return [d for y in x for d in _flat(y)]
    return [x] + _flat(x.get("@graph") or []) if isinstance(x, dict) else []


def facts(raw: str) -> tuple[list[str], str]:
    """Shops and magazines describe their page for machines (schema.org): price, stock, rating; sometimes the whole article text."""
    out, body = [], ""
    one = lambda v: str((v[0] if isinstance(v, list) and v else v) or "") if not isinstance(v, dict) else str(v.get("name") or v.get("@value") or "")
    for m in re.findall(r"(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>", raw)[:12]:
        try: items = _flat(json.loads(html.unescape(m) if "&quot;" in m else m, strict=False))
        except Exception: continue
        for d in items:
            kind = " ".join(d["@type"]) if isinstance(d.get("@type"), list) else str(d.get("@type"))
            if len(one(d.get("articleBody"))) > len(body): body = one(d.get("articleBody"))
            if "Product" not in kind or not one(d.get("name")) or len(out) >= 3: continue
            offers = [o for o in _flat(d.get("offers") or []) if o.get("price") or o.get("lowPrice")]; r = d.get("aggregateRating") or {}; r = r if isinstance(r, dict) else {}
            line = [one(d["name"])] + ([f"brand {one(d.get('brand'))}"] if one(d.get("brand")) else [])
            if offers:
                p = sorted({(float(re.sub(r"[^\d.]", "", str(o.get("price") or o.get("lowPrice")).replace(",", ".")) or 0), str(o.get("priceCurrency") or "")) for o in offers} - {(0.0, "")})
                if p: line.append(f"price {p[0][0]:g}" + (f" to {p[-1][0]:g}" if p[-1][0] != p[0][0] else "") + f" {p[0][1]}")
                stock = {str(o.get("availability") or "").rsplit("/", 1)[-1] for o in offers} - {""}
                if stock: line.append("availability " + ", ".join(sorted(stock)[:3]))
            if r.get("ratingValue"): line.append(f"rating {r['ratingValue']} ({r.get('reviewCount') or r.get('ratingCount') or '?'} reviews)")
            if len(line) > 1: out.append("Product data of this page: " + "; ".join(line))
    return out, body


def read(ct: str, b: bytes, url: str, links: bool = False) -> dict:
    """{"title","date","text" (Markdown),"facts"} or {"error"}."""
    if "pdf" in ct or b[:5] == b"%PDF-":
        import pypdf
        r = pypdf.PdfReader(io.BytesIO(b)); return {"title": str((r.metadata or {}).get("/Title") or ""), "date": "", "facts": [], "text": "\n\n".join((p.extract_text() or "") for p in r.pages[:40])}
    if not ("html" in ct or "xml" in ct or not ct):
        if "text" in ct or "json" in ct: return {"title": "", "date": "", "facts": [], "text": b.decode("utf-8", "replace")}
        return {"error": f"not readable as text ({ct[:40]})"}
    d = trafilatura.bare_extraction(b, url=url, include_tables=True, include_links=links, include_formatting=True, include_comments=False, favor_recall=True, with_metadata=True)
    raw = b.decode("utf-8", "replace"); f, body = facts(raw); text = (d and d.text) or ""
    if len(body) > 1.5 * len(text): text = re.sub(r"<[^>]+>", " ", html.unescape(body))
    if len(text) < 200:
        m = re.search(r'(?is)<meta[^>]+(?:name|property)="(?:og:)?description"[^>]+content="([^"]{40,})"', raw); text = (html.unescape(m.group(1)) + "\n" if m else "") + text
    if len(text.strip()) < 80 and not f: return {"error": "the page has (almost) no text without scripts"}
    return {"title": (d and d.title) or "", "date": "" if "wikipedia.org" in url else (d and d.date) or "", "text": text, "facts": f}


def sentences(p: str) -> list[str]:
    out, start = [], 0
    for m in END.finditer(p):
        if SHORT.search(p[start:m.end()]): continue                      # "Dr. Meyer", "24. Dezember" is not the end of a sentence
        out.append(p[start:m.end()].strip()); start = m.end()
    out.append(p[start:].strip()); return [s for s in out if s]


def sections(text: str, size: int = 600) -> list[tuple[str, str]]:
    """[(heading, section)]. Whole sentences only: half a sentence makes the model name the wrong person. A split paragraph repeats its last sentence,
    a split table repeats its first row (otherwise nobody knows what the numbers mean)."""
    out, cur, head = [], "", ""
    def push(s):
        if len(s.strip()) >= 40: out.append((head, s.strip()))
    lines = [x.strip() for x in re.split(r"\n+", text)]; k = 0
    while k < len(lines):
        p = lines[k]; k += 1
        if not p: continue
        h = re.match(r"^#{1,6}\s+(.{2,160})$", p)
        if h: push(cur); cur = ""; head = re.sub(r"[*_`]", "", h.group(1)).strip(); continue
        if p.startswith("|"):
            t = [p]
            while k < len(lines) and lines[k].startswith("|"): t.append(lines[k]); k += 1
            t = [x for x in t if not re.fullmatch(r"[|\s:-]+", x)]
            if not t: continue
            push(cur); cur = ""; part = t[0]
            for row in t[1:]:
                if len(part) + len(row) > size and part != t[0]: push(part); part = t[0]
                part += "\n" + row
            push(part[:size * 3]); continue
        if len(p) <= size * 1.5:
            if cur and len(cur) + len(p) > size: push(cur); cur = ""
            cur = f"{cur}\n{p}" if cur else p; continue
        push(cur); cur = ""; part, fresh = [], False
        for s in sentences(p):
            while len(s) > size * 2:                                     # lists without full stops
                cut = s.rfind(" ", size, size * 2); cut = cut if cut > 0 else size * 2
                if fresh: push(" ".join(part))
                part, fresh = [], False; push(s[:cut]); s = s[cut:].strip()
            if part and fresh and len(" ".join(part)) + len(s) > size:
                push(" ".join(part)); part = part[-1:] if len(part[-1]) < size // 2 else []
            part.append(s); fresh = True
        if part and fresh: cur = " ".join(part)
    push(cur); return out


def excerpts(text: str) -> list[tuple[str, str]]:
    """The free indexes return several excerpts of a page glued together."""
    out = [s for part in re.split(r"\n?\s*(?:\[\s*\.\.\.\s*\]|\n\s*\.\.\.\s*\n)\s*", text) for s in sections(part)]
    return out or ([("", text)] if len(text) >= 40 else [])
