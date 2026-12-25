"""Where candidates come from. Every source is asked at the same time; one that fails or is slow is simply missing.

SearXNG (your own instance) gives links with a preview. Exa, Parallel and Keenable have free endpoints for agents (no key, limited rate)
that already return text excerpts, so a page counts even when the site itself refuses to be read. Only the search words are sent, never the question."""
import json, os, re, time, uuid
import httpx

SEARXNG = os.environ.get("SEARXNG_URL", "http://127.0.0.1:8888")
_c = httpx.Client(timeout=6, trust_env=False, headers={"User-Agent": "personal-assistant/1.0"})
_session = uuid.uuid4().hex                                               # random per start, Parallel uses it to count requests


def hit(url, title, text, date="", src="") -> dict:
    return {"url": url, "title": re.sub(r"\s+", " ", title or "").strip(), "text": (text or "").strip(), "date": (date or "")[:10], "src": src}


def searxng(q: str, **extra) -> list[dict]:
    d = _c.get(f"{SEARXNG}/search", params={"q": q, "format": "json", **extra}).json()
    return [hit(r["url"], r.get("title"), r.get("content"), r.get("publishedDate"), "searxng") for r in d.get("results", []) if r.get("url")]


def _mcp(url: str, tool: str, args: dict) -> str:
    r = _c.post(url, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}, headers={"Accept": "application/json, text/event-stream"})
    if r.status_code != 200: raise RuntimeError(f"HTTP {r.status_code}")
    body = r.content.decode("utf-8", "replace"); parts = [body] if body.lstrip().startswith("{") else [l[6:] for l in re.split(r"\r\n|\r|\n", body) if l.startswith("data: ")]
    for p in parts:
        d = json.loads(p); res = d.get("result") or {}; text = " ".join(c.get("text", "") for c in res.get("content") or [])
        if d.get("error") or res.get("isError"): raise RuntimeError(str(d.get("error") or text)[:200])
        if text: return text
    raise RuntimeError("empty answer")


def exa(q: str) -> list[dict]:
    out = []
    for block in _mcp("https://mcp.exa.ai/mcp", "web_search_exa", {"query": q, "numResults": 10}).split("\n---\n"):
        f = {k: (m.group(1).strip() if (m := re.search(rf"(?m)^{k}:[ \t]*(.*)$", block)) else "") for k in ("Title", "URL", "Published")}
        text = block.split("Highlights:", 1)[1] if "Highlights:" in block else ""
        if f["URL"]: out.append(hit(f["URL"], f["Title"], text, f["Published"] if re.match(r"\d{4}-", f["Published"]) else "", "exa"))
    return out


def parallel(q: str) -> list[dict]:
    d = json.loads(_mcp("https://search.parallel.ai/mcp", "web_search", {"objective": q, "search_queries": [q], "session_id": _session}))
    return [hit(r.get("url"), r.get("title"), "\n...\n".join(r.get("excerpts") or []), r.get("publish_date"), "parallel") for r in d.get("results") or [] if r.get("url")]


def keenable(q: str) -> list[dict]:
    r = _c.post("https://api.keenable.ai/v1/search/public", json={"query": q, "max_results": 10}, headers={"X-Keenable-Title": "personal-assistant"})
    if r.status_code != 200: raise RuntimeError(f"HTTP {r.status_code}")
    return [hit(x.get("url"), x.get("title"), x.get("snippet") or x.get("description"), x.get("published_date") or x.get("published_at"), "keenable") for x in r.json().get("results") or [] if x.get("url")]


ALL = {"searxng": searxng, "exa": exa, "parallel": parallel, "keenable": keenable}


def key(url: str) -> str:
    """The same page under slightly different addresses."""
    u = re.sub(r"^https?://(www\.|m\.|amp\.)?", "", url.split("#")[0]); u = re.sub(r"[?&](utm_[^&]*|gclid|fbclid|srsltid|ref|wt_mc)=?[^&]*", "", u); return u.rstrip("/?&").lower()
