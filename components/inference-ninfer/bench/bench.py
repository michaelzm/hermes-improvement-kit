#!/usr/bin/env python3
"""Same requests against whichever Qwen4 server runs on :8000 (HyperQwen or ninfer-all), for a fair comparison.

    python3 bench.py LABEL [base_url]      -> prints a summary, writes results-LABEL.json next to this file

Measures time to first token and decode tok/s from the stream, and checks the answers: German prose (server
default sampling, as Hermes sends it), reasoning, an OCR-style correction (what archivki does), a synthetic invoice
image against its known text, a tool call, a JSON schema (what Hindsight does), a ~30k-token prompt with a fact in
the middle, the same prompt again (prefix cache), and two requests at once.
"""
import base64, difflib, json, random, re, sys, threading, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LABEL = sys.argv[1]
URL = (sys.argv[2] if len(sys.argv) > 2 else "http://127.0.0.1:8000/v1").rstrip("/")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def stream(body, timeout=900):
    body = dict(body, model="qwen4", stream=True, stream_options={"include_usage": True})
    req = urllib.request.Request(URL + "/chat/completions", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time(); first = last = None; content = reasoning = ""; usage = {}; calls = {}; finish = None
    with urllib.request.urlopen(req, timeout=timeout) as r:
        for raw in r:
            line = raw.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            d = json.loads(line[5:])
            usage = d.get("usage") or usage
            for ch in d.get("choices") or []:
                delta = ch.get("delta") or {}
                piece = (delta.get("content") or "") + (delta.get("reasoning_content") or delta.get("reasoning") or "")
                for tc in delta.get("tool_calls") or []:
                    c = calls.setdefault(tc.get("index", 0), {"name": "", "arguments": ""})
                    f = tc.get("function") or {}
                    c["name"] += f.get("name") or ""; c["arguments"] += f.get("arguments") or ""
                    piece += "x"
                if piece:
                    now = time.time(); first = first or now; last = now
                content += delta.get("content") or ""
                reasoning += delta.get("reasoning_content") or delta.get("reasoning") or ""
                finish = ch.get("finish_reason") or finish
    n = usage.get("completion_tokens", 0)
    dec = (n - 1) / (last - first) if first and last and last > first and n > 1 else None
    return {"ttft": round(first - t0, 2) if first else None, "tokens": n, "prompt_tokens": usage.get("prompt_tokens"),
            "decode_tps": round(dec, 1) if dec else None, "total_s": round(time.time() - t0, 1), "finish": finish,
            "content": content, "reasoning_chars": len(reasoning), "tool_calls": list(calls.values())}


def sim(a, b):
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    return round(difflib.SequenceMatcher(None, norm(a), norm(b)).ratio(), 3)


def numbers(s):
    return re.findall(r"\d+(?:[.,]\d+)*", s)


def num_recall(truth, got):
    t = numbers(truth); g = set(numbers(got))
    return round(sum(x in g for x in t) / len(t), 3)


R = {}
RUN = f"Lauf {random.randrange(10**9)}.\n"   # unique start: no prefix-cache hits from earlier runs
off = {"chat_template_kwargs": {"enable_thinking": False}}

# 1 German prose at server defaults (no temperature: the server's default sampling applies, as for Hermes)
for i, topic in enumerate(["die Geschichte der Münchner U-Bahn", "warum Sauerteigbrot länger frisch bleibt",
                           "Tipps für einen ruhigen Sonntag mit Kindern"]):
    r = stream({**off, "max_tokens": 700, "messages": [{"role": "user", "content":
               f"Schreibe einen zusammenhängenden Text von etwa 350 Wörtern über {topic}."}]})
    r["cjk_chars"] = len(CJK.findall(r["content"]))
    R[f"prose_de_{i}"] = r

# 2 reasoning (thinking on, low effort)
r = stream({"reasoning_effort": "low", "max_tokens": 4000, "messages": [{"role": "user", "content":
           "Ein Schläger und ein Ball kosten zusammen 1,10 €. Der Schläger kostet 1,00 € mehr als der Ball. "
           "Wie viel kostet der Ball? Antworte am Ende mit 'Antwort: X Cent'."}]})
r["correct"] = bool(re.search(r"Antwort:\s*5\s*Cent", r["content"]))
R["reason"] = r

# 3 OCR-style correction: copy a German text, fixing OCR errors (archivki's transcription task, greedy)
truth = (HERE / "rechnung.txt").read_text()
noisy = (truth.replace("Rechnung", "Rechnunq").replace("München", "Mnchen").replace("128,83", "l28,83")
         .replace("abgebucht", "abqebucht").replace("Zählermiete", "Zah1ermiete"))
r = stream({**off, "temperature": 0, "max_tokens": 1200, "messages": [{"role": "user", "content":
           "Der folgende Text stammt aus einer OCR und enthält Erkennungsfehler. Gib den vollständigen Text "
           "korrigiert zurück, Zeile für Zeile, ohne Kommentar:\n\n" + noisy}]})
r["similarity"] = sim(truth, r["content"]); r["numbers"] = num_recall(truth, r["content"])
R["ocr_copy"] = r

# 4 image: transcribe the synthetic invoice
img = base64.b64encode((HERE / "rechnung.png").read_bytes()).decode()
r = stream({**off, "temperature": 0, "max_tokens": 1500, "messages": [{"role": "user", "content": [
    {"type": "text", "text": RUN},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + img}},
    {"type": "text", "text": "Transkribiere den gesamten Text dieses Dokuments exakt, Zeile für Zeile, ohne Kommentar."}]}]})
r["similarity"] = sim(truth, r["content"]); r["numbers"] = num_recall(truth, r["content"])
R["vision"] = r

# 5 tool call (thinking on, as Hermes uses tools)
r = stream({"reasoning_effort": "low", "max_tokens": 2000, "messages": [{"role": "user", "content":
           "Wie wird das Wetter morgen in Augsburg?"}], "tools": [{"type": "function", "function": {
           "name": "get_weather", "description": "Wettervorhersage für eine Stadt",
           "parameters": {"type": "object", "properties": {"city": {"type": "string"},
                          "day": {"type": "string", "enum": ["heute", "morgen"]}}, "required": ["city", "day"]}}}]})
try:
    a = json.loads(r["tool_calls"][0]["arguments"])
    r["correct"] = r["tool_calls"][0]["name"] == "get_weather" and a.get("city") == "Augsburg" and a.get("day") == "morgen"
except Exception:
    r["correct"] = False
R["tool"] = r

# 6 JSON schema (Hindsight's fact extraction style)
schema = {"type": "object", "properties": {"facts": {"type": "array", "items": {"type": "object", "properties": {
    "subject": {"type": "string"}, "fact": {"type": "string"}}, "required": ["subject", "fact"]}}},
    "required": ["facts"], "additionalProperties": False}
r = stream({**off, "temperature": 0, "max_tokens": 800, "messages": [{"role": "user", "content":
           "Extrahiere die Fakten: 'Anna fährt jeden Dienstag mit dem Rad ins Büro. Ihr Bruder Tom wohnt in Graz "
           "und trinkt keinen Kaffee.'"}], "response_format": {"type": "json_schema", "json_schema": {
           "name": "facts", "schema": schema, "strict": True}}})
try:
    r["correct"] = len(json.loads(r["content"])["facts"]) >= 3
except Exception:
    r["correct"] = False
R["json_schema"] = r

# 7 long prompt (~30k tokens) with one fact in the middle, then the same prompt again (prefix cache)
rng = random.Random(7)
words = ("Akte Bericht Messung Ventil Leitung Abschnitt Prüfung Wert Anlage Kunde Termin Lager Menge Teil Gerät "
         "Zustand Wartung Kosten Hinweis Stelle Fahrzeug Kontrolle Datum Ergebnis Station Bereich Auftrag").split()
paras = [" ".join(rng.choice(words) + ("," if rng.random() < .1 else "") for _ in range(60)) + "." for _ in range(330)]
paras.insert(165, "Wichtig: Der Code für das hintere Tor lautet 7319.")
doc = RUN + "\n\n".join(paras)
for tag in ("long", "long_cached"):
    r = stream({**off, "temperature": 0, "max_tokens": 30, "messages": [{"role": "user", "content":
               doc + "\n\nWie lautet der Code für das hintere Tor? Antworte nur mit der Zahl."}]})
    r["correct"] = "7319" in r["content"]
    r["prefill_tps"] = round(r["prompt_tokens"] / r["ttft"]) if r["ttft"] and r["prompt_tokens"] else None
    R[tag] = r

# 8 two requests at once (Nemo and the document reader together)
out = {}
def one(k, topic):
    out[k] = stream({**off, "max_tokens": 500, "messages": [{"role": "user", "content":
                     f"Schreibe etwa 300 Wörter über {topic}."}]})
t0 = time.time()
th = [threading.Thread(target=one, args=(k, t)) for k, t in (("a", "den Starnberger See"), ("b", "Kaffeeanbau"))]
[t.start() for t in th]; [t.join() for t in th]
R["parallel2"] = {"total_s": round(time.time() - t0, 1), "tokens": out["a"]["tokens"] + out["b"]["tokens"],
                  "agg_tps": round((out["a"]["tokens"] + out["b"]["tokens"]) / (time.time() - t0), 1),
                  "each_decode_tps": [out["a"]["decode_tps"], out["b"]["decode_tps"]]}

(HERE / f"results-{LABEL}.json").write_text(json.dumps(R, ensure_ascii=False, indent=1))
print(f"== {LABEL}")
for k, r in R.items():
    keys = [x for x in ("ttft", "decode_tps", "prefill_tps", "agg_tps", "each_decode_tps", "tokens", "prompt_tokens",
                        "finish", "correct", "similarity", "numbers", "cjk_chars", "reasoning_chars") if r.get(x) is not None]
    print(f"{k:12s} " + "  ".join(f"{x}={r[x]}" for x in keys))
for k in ("prose_de_0", "vision"):
    print(f"--- {k}:\n{R[k]['content'][:600]}")
