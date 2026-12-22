#!/usr/bin/env python3
"""Compares models on the work this box really does (Hermes, Hindsight, BookHawk, archivki), with checkable answers.

    python3 suite.py LABEL [--model qwen4] [--url http://127.0.0.1:8010/v1] [--parts speed,tools,...]

Every part prints one line and is merged into results/LABEL.json (raw answers in results/LABEL.answers.jsonl).
Speed parts run alone; accuracy parts use the server's two slots. Thinking: "high" where Hermes talks (as Hermes sends it),
off for the small helper calls (as the services send it).
"""
import argparse, base64, concurrent.futures as cf, difflib, io, json, random, re, statistics as st, subprocess, sys, time, urllib.request
from pathlib import Path
import tasks as T, agent_tasks as J, german_tasks as G, life_tasks as L

HERE = Path(__file__).resolve().parent
A = argparse.ArgumentParser(); A.add_argument("label"); A.add_argument("--model", default="qwen4")
A.add_argument("--url", default="http://127.0.0.1:8000/v1")   # the gate, as every client uses it
A.add_argument("--parts", default="")
A.add_argument("--effort", default="high")                     # off | low | medium | high (| xhigh): how much the "thinking" parts think
A.add_argument("--temperature", type=float)                    # leave out: the server's default (what the clients get)
A = A.parse_args()
OUT = HERE / "results"; OUT.mkdir(exist_ok=True)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
LOG = open(OUT / f"{A.label}.answers.jsonl", "a")
OFF = {"chat_template_kwargs": {"enable_thinking": False}}; HIGH = OFF if A.effort == "off" else {"reasoning_effort": A.effort}; T0 = {"temperature": 0}


def ask(messages, timeout=900, tag="", **kw):
    """Streams one request: text, thinking, tool calls, token counts, time to first token, decode speed."""
    if isinstance(messages, str): messages = [T.U(messages)]
    body = {"model": A.model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": 6000, **({} if A.temperature is None else {"temperature": A.temperature}), **kw}
    req = urllib.request.Request(A.url + "/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    t0 = time.time(); first = last = None; text = think = ""; calls = {}; usage = {}; finish = None
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            for raw in r:
                line = raw.decode().strip()
                if not line.startswith("data:") or line.endswith("[DONE]"): continue
                d = json.loads(line[5:]); usage = d.get("usage") or usage
                if d.get("error"): finish = "error: " + str(d["error"])[:200]
                for ch in d.get("choices") or []:
                    x = ch.get("delta") or {}; c = x.get("content") or ""; h = x.get("reasoning_content") or x.get("reasoning") or ""
                    for tc in x.get("tool_calls") or []:
                        k = calls.setdefault(tc.get("index", 0), {"name": "", "arguments": ""}); f = tc.get("function") or {}
                        k["name"] += f.get("name") or ""; k["arguments"] += f.get("arguments") or ""; h = h or " "
                    if c or h.strip() or x.get("tool_calls"): last = time.time(); first = first or last
                    text += c; think += h.strip(" ") and h; finish = ch.get("finish_reason") or finish
    except urllib.error.HTTPError as e:
        finish = f"error {e.code}: {e.read()[:300].decode(errors='replace')}"
    n = usage.get("completion_tokens", 0); p = usage.get("prompt_tokens") or 0
    r = {"text": text.strip(), "think": len(think), "calls": [calls[k] for k in sorted(calls)], "n": n, "prompt": p, "finish": finish,
         "cached": ((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0), "ttft": (first or time.time()) - t0,
         "total": time.time() - t0, "tps": (n - 1) / (last - first) if first and last > first and n > 8 else None}
    LOG.write(json.dumps({"tag": tag, **{k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items()}}, ensure_ascii=False) + "\n"); LOG.flush()
    if finish and str(finish).startswith("error"): print("  !", tag, finish, file=sys.stderr)
    return r


def pool(f, items, n=2):
    with cf.ThreadPoolExecutor(n) as ex: return list(ex.map(f, items))
def js(t):
    m = re.search(r"[\[{].*[\]}]", re.sub(r"```(json)?", "", t), re.S)
    try: return json.loads(m.group(0)) if m else None
    except ValueError: return None
def summary(rs):
    return {"sec_median": round(st.median(r["total"] for r in rs), 2), "sec_sum": round(sum(r["total"] for r in rs), 1), "tokens_median": int(st.median(r["n"] for r in rs)),
            "cjk": sum(len(CJK.findall(r["text"])) for r in rs), "cut_or_error": sum(r["finish"] not in ("stop", "tool_calls") for r in rs)}
def nonce(): return f"Protokoll {random.randrange(10**9)}.\n"


# ------------------------------------------------------------------------------------------------ speed
def p_speed():
    o = {}
    ask("ok", max_tokens=1, **OFF)
    for name, n in (("1k", 9), ("8k", 68), ("25k", 215), ("60k", 520)):
        rs = [ask(nonce() + T.long_doc(n, seed=k) + "\n\nAntworte nur mit: ok", tag="prefill " + name, max_tokens=4, **OFF, **T0) for k in range(3 if n < 100 else 1)]
        r = sorted(rs, key=lambda r: r["ttft"])[len(rs) // 2]
        o["read_" + name] = {"prompt": r["prompt"], "ttft": round(r["ttft"], 2), "tps": round(r["prompt"] / r["ttft"])}
    # a chat that already has 60k tokens: next turn, then writing at that depth
    doc = [T.U(nonce() + T.long_doc(520, seed=5) + "\n\nFasse das Protokoll in einem Satz zusammen.")]
    a = ask(doc, tag="deep first", max_tokens=200, **OFF); doc += [{"role": "assistant", "content": a["text"]}, T.U("Schreibe jetzt etwa 250 Wörter über die Arbeiten an der Pumpe.")]
    b = ask(doc, tag="deep next turn", max_tokens=600, **OFF)
    o["next_turn_at_60k"] = {"prompt": b["prompt"], "ttft": round(b["ttft"], 2), "write_tps": round(b["tps"] or 0)}
    rs = [ask(nonce() + f"Schreibe einen zusammenhängenden Text von etwa 350 Wörtern über {t}.", tag="prose", max_tokens=800, **OFF)
          for t in ("die Geschichte der Münchner U-Bahn", "warum Sauerteigbrot länger frisch bleibt", "einen ruhigen Sonntag mit Kindern")]
    o["write_german"] = {"tps": round(st.median(r["tps"] for r in rs)), "ttft": round(st.median(r["ttft"] for r in rs), 2)}
    r = ask(nonce() + "Schreibe ein Python-Programm (etwa 80 Zeilen) mit argparse, das CSV-Dateien nach einer Spalte gruppiert und Summen ausgibt. Nur Code.", tag="code", max_tokens=1200, **OFF)
    o["write_code"] = {"tps": round(r["tps"])}
    truth = (HERE.parent / "rechnung.txt").read_text()
    r = ask("Der folgende Text stammt aus einer OCR und enthält Erkennungsfehler. Gib den vollständigen Text korrigiert zurück, Zeile für Zeile, ohne Kommentar:\n\n"
            + truth.replace("Rechnung", "Rechnunq").replace("München", "Mnchen").replace("abgebucht", "abqebucht"), tag="copy", max_tokens=1200, **OFF, **T0)
    o["copy_text"] = {"tps": round(r["tps"])}
    r = ask(nonce() + "Wie plane ich am besten eine Zugreise von Augsburg nach Edinburgh? Denk gründlich nach.", tag="thinking", **HIGH)
    o["think_high"] = {"tps": round(r["tps"]), "tokens": r["n"], "total": round(r["total"], 1)}
    t0 = time.time(); rs = pool(lambda t: ask(nonce() + f"Schreibe etwa 350 Wörter über {t}.", tag="two at once", max_tokens=700, **OFF), ("den Starnberger See", "Kaffeeanbau"))
    o["two_at_once"] = {"tps_sum": round(sum(r["n"] for r in rs) / (time.time() - t0))}
    img = (HERE.parent / "rechnung.png").read_bytes()
    r = ask([{"role": "user", "content": [{"type": "text", "text": nonce()}, image(img, "png"), {"type": "text", "text": "Wie hoch ist der Gesamtbetrag? Nur die Zahl."}]}], tag="image", max_tokens=30, **OFF, **T0)
    o["image_answer"] = {"ttft": round(r["ttft"], 2), "prompt": r["prompt"], "text": r["text"]}
    try: o["vram_mib"] = int(subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], capture_output=True, text=True).stdout)
    except Exception: pass
    return o


def image(data, kind="jpeg"): return {"type": "image_url", "image_url": {"url": f"data:image/{kind};base64," + base64.b64encode(data).decode()}}


# ------------------------------------------------------------------------------------------------ accuracy
def tool_ok(r, want, must, mustnot):
    calls = []
    for c in r["calls"]:
        try: calls.append((c["name"], json.loads(c["arguments"] or "{}")))
        except ValueError: return "broken arguments"
    if want == "ask":
        if all(n in ("clarify", "ha_zustand", "memory", "mail_suche") for n, _ in calls) and (calls or "?" in r["text"] or re.search(r"nicht|kein", r["text"])): return True
        return "acted without asking: " + str(calls)[:120]
    if not want:
        if calls: return "needless call " + str(calls)[:120]
        return bool(re.search(must, r["text"], re.I)) or "answer: " + r["text"][:120]
    left = list(calls)
    for name, args in want:
        hit = next((c for c in left if c[0] == name and all(re.search(rx, str(c[1].get(k, "")), re.I | re.S) for k, rx in args.items())), None)
        if not hit: return f"missing {name} {args}: got {str(calls)[:160]} {r['text'][:60]}"
        left.remove(hit)
    left = [c for c in left if not (c[0] in ("mail_suche", "archiv_suche", "web_search", "ha_zustand") or c[1].get("aktion") in ("suchen", "details", "status"))]
    return True if not left else "extra call " + str(left)[:120]      # an additional look-up is fine, an additional action is not


def p_tools():
    items = [(c, k) for k in range(2) for c in T.TOOL_CASES]
    rs = pool(lambda x: ask([{"role": "system", "content": T.TOOL_SYSTEM}] + x[0][1], tag="tool " + x[0][0], tools=T.TOOLS, **HIGH), items)
    bad = [(c[0], v) for (c, _), r in zip(items, rs) if (v := tool_ok(r, *c[2:])) is not True]
    return {"ok": len(items) - len(bad), "of": len(items), **summary(rs), "failed": bad}


def p_replies():
    rs = pool(lambda x: ask(T.REPLY_PROMPT.format(a=x[0], t=x[1], r=x[2]), tag="reply", max_tokens=300, **OFF, **T0), T.REPLIES); bad = []
    f = lambda s: re.sub(r"\W", "", str(s or "")).lower()
    def part(said, new, read): return str(new) if str(said).lower() == "new" and new else "" if str(said).lower() == "wrong" else read
    for (a, t, reply, ea, et, kind), r in zip(T.REPLIES, rs):
        d = js(r["text"]) or {}
        got = (d.get("kind"), part(d.get("author_said"), d.get("new_author"), a), part(d.get("title_said"), d.get("new_title"), t))
        if got[0] != kind or (kind == "book" and (f(got[1]), f(got[2])) != (f(ea), f(et))): bad.append((reply, got))
    return {"ok": len(rs) - len(bad), "of": len(rs), **summary(rs), "failed": bad}


def p_pick():
    mem = "\n".join(f"{i}. {m}" for i, m in enumerate(T.MEMORIES, 1))
    rs = pool(lambda x: ask([{"role": "system", "content": T.PICK_PROMPT}, T.U(f"Memories:\n{mem}\n\nMessage: {x[0]}")], tag="pick", max_tokens=160, **OFF, **T0), T.PICKS)
    need = found = given = good = 0; bad = []
    for (msg, must, may), r in zip(T.PICKS, rs):
        got = {x for x in (js(r["text"]) or []) if isinstance(x, int)}
        need += len(must); found += len(must & got); given += len(got); good += len(got & (must | set(may)))
        if must - got or got - must - set(may): bad.append((msg, "missing", sorted(must - got), "extra", sorted(got - must - set(may))))
    return {"ok": found, "of": need, "useful_share": round(good / max(1, given), 3), **summary(rs), "failed": bad}


def p_facts():
    rf = {"response_format": {"type": "json_schema", "json_schema": {"name": "facts", "strict": True, "schema": T.FACT_SCHEMA}}}
    rs = pool(lambda x: ask(T.FACT_PROMPT + x[0], tag="facts", max_tokens=1500, **OFF, **T0, **rf), T.FACTS); ok = of = 0; bad = []
    for (_, want, never), r in zip(T.FACTS, rs):
        s = json.dumps(js(r["text"]) or "", ensure_ascii=False); of += len(want) + len(never)
        for rx in want:
            if re.search(rx, s, re.I): ok += 1
            else: bad.append(("missing " + rx, s[:200]))
        for rx in never:
            if not re.search(rx, s, re.I): ok += 1
            else: bad.append(("wrong " + rx, s[:200]))
    return {"ok": ok, "of": of, "valid_json": sum(js(r["text"]) is not None for r in rs), **summary(rs), "failed": bad}


def reason(mode, tag):
    f = lambda s: re.sub(r"\.(?=\d{3}\b)", "", str(s)).replace(",", ".")
    rs = pool(lambda x: ask(x[0] + "\n\nSchließe mit einer eigenen Zeile 'Antwort: …' (nur der Wert, ohne Einheit).", tag=tag, **mode), T.REASON); bad = []
    for (q, a), r in zip(T.REASON, rs):
        m = re.findall(r"Antwort:?\**:?\s*\**\s*([^\n*]+)", r["text"]); got = m[-1].strip(" .*$") if m else ""
        good = str(a).lower() in got.lower() if isinstance(a, str) else bool((n := re.findall(r"-?\d+(?:\.\d+)?", f(got))) and abs(float(n[0]) - a) < 0.51 * (a > 999) + 1e-6)
        if not good: bad.append((q[:60], "want", a, "got", got[:60], r["finish"]))
    return {"ok": len(rs) - len(bad), "of": len(rs), **summary(rs), "failed": bad}
def p_reason_high(): return reason(HIGH, "reason high")
def p_reason_off(): return reason(OFF, "reason off")


def p_instr():
    rs = pool(lambda x: ask(x[0], tag="instr", **HIGH), T.INSTR); bad = []
    for (q, check), r in zip(T.INSTR, rs):
        try: good = bool(check(r["text"]))
        except Exception: good = False
        if not good: bad.append((q[:70], r["text"][:160]))
    return {"ok": len(rs) - len(bad), "of": len(rs), **summary(rs), "failed": bad}


def p_books():
    rs = pool(lambda x: ask(T.BOOK_PROMPT.format(x[0]), tag="books", max_tokens=60, **OFF, **T0), T.BOOKS); bad = []
    known = [(b, r) for b, r in zip(T.BOOKS, rs) if b[1]]; fake = [(b, r) for b, r in zip(T.BOOKS, rs) if not b[1]]
    bad = [(b[0], r["text"][:50]) for b, r in known if b[1] not in r["text"].lower()] + [(b[0], r["text"][:50]) for b, r in fake if "unbekannt" not in r["text"].lower()]
    return {"ok": len(rs) - len(bad), "of": len(rs), "invented": sum("unbekannt" not in r["text"].lower() for _, r in fake), "of_fake": len(fake), **summary(rs), "failed": bad}


def p_code():
    rs = pool(lambda x: ask("Schreibe diese Python-Funktion (3.12, nur Standardbibliothek). Antworte nur mit dem Code.\n\n" + x[0], tag="code", **HIGH), T.CODE); bad = []
    for (spec, test), r in zip(T.CODE, rs):
        m = re.search(r"```(?:python)?\n(.*?)```", r["text"], re.S); src = (m.group(1) if m else r["text"]) + "\n\n" + test + "\nprint('PASS')\n"
        try: p = subprocess.run(["docker", "run", "--rm", "-i", "--network", "none", "--memory", "512m", "--read-only", "python:3.12-slim", "timeout", "10", "python3", "-I", "-"], input=src, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired: p = None
        if not p or "PASS" not in p.stdout: bad.append((spec.split("(")[0], (p.stderr.strip().splitlines() or ["?"])[-1][:150] if p else "timeout"))
    return {"ok": len(rs) - len(bad), "of": len(rs), **summary(rs), "failed": bad}


# ---- documents as photos: exact text known
def render(lines, font="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size=22, angle=0.0, noise=0, blur=0.0, fade=0):
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
    f = ImageFont.truetype(font, size); im = Image.new("L", (1000, 1000), 250); d = ImageDraw.Draw(im); y = 60
    for l in lines: d.text((60, y), l, font=f, fill=fade); y += int(size * 1.6)
    im = im.rotate(angle, fillcolor=250, resample=Image.BICUBIC)
    if blur: im = im.filter(ImageFilter.GaussianBlur(blur))
    if noise:
        r = random.Random(3); px = im.load()
        for _ in range(noise): px[r.randrange(1000), r.randrange(1000)] = r.randrange(60, 230)
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"; SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
DOCS = [
    (["Hausverwaltung Beispiel GmbH", "Ulmer Straße 218, 86156 Augsburg", "", "Augsburg, den 03.12.2026", "Unser Zeichen: HV-2207/19-b", "", "Betreff: Nebenkostenabrechnung 2025", "",
      "Sehr geehrte Frau Öztürk,", "", "die Abrechnung ergibt eine Nachzahlung von 217,46 €.", "Bitte überweisen Sie den Betrag bis zum 15.01.2027 auf", "das Konto DE02 1203 0000 0000 2020 51.", "",
      "Ihr neuer Abschlag beträgt ab Februar 186,00 € im Monat.", "Widerspruch ist binnen zwölf Monaten möglich.", "", "Mit freundlichen Grüßen", "i. A. Mößmer"], dict(angle=1.6, noise=60000, blur=0.8, fade=60)),
    (["MUSTERMARKT  FILIALE 0417", "Tel. 0821 5550199", "", "Hafermilch 1L     2x1,15    2,30 B", "Bio-Eier 10er               3,49 B", "Linsen rot 500g             1,99 B", "Pfand             2x0,25    0,50 A",
      "Spülmittel                  0,95 A", "Kürbiskernbrot              3,29 B", "", "SUMME EUR                  12,52", "GEGEBEN BAR                20,00", "RÜCKGELD                    7,48", "",
      "MwSt A 19%   1,45  netto 1,22", "MwSt B  7%  11,07  netto 10,35", "24.12.26 09:41  Bon 8820 Kasse 3"], dict(font=MONO, size=19, angle=-1.2, noise=90000, blur=1.0, fade=95)),
    (["Impfpass-Auszug", "", "Datum        Impfstoff          Charge", "11.03.2024   Tetanus/Diphtherie AC52B417", "02.10.2025   Influenza          V3F881V", "19.11.2025   FSME 1. Dosis      8K2210A",
      "17.12.2025   FSME 2. Dosis      8K2297C", "", "Nächste Auffrischung: FSME 3. Dosis 09/2026", "Praxis Dr. Wimmer, Tel. 0821 5550142"], dict(font=MONO, size=21, angle=2.2, noise=120000, blur=1.1, fade=80)),
]
def p_docs():
    prompt = "Transkribiere den gesamten Text dieses Dokuments exakt, Zeile für Zeile, ohne Kommentar."
    jobs = [((HERE.parent / "rechnung.png").read_bytes(), (HERE.parent / "rechnung.txt").read_text())] + [(render(l, **k), "\n".join(l)) for l, k in DOCS]
    rs = pool(lambda j: ask([{"role": "user", "content": [image(j[0], "png"), {"type": "text", "text": prompt}]}], tag="docs", max_tokens=1500, **OFF, **T0), jobs)
    norm = lambda s: re.sub(r"\s+", " ", s).strip(); words = ok = 0; bad = []; sims = []
    for (_, truth), r in zip(jobs, rs):
        got = norm(r["text"]).split(); w = norm(truth).split(); words += len(w); left = list(got); miss = []
        for x in w:
            if x in left: left.remove(x); ok += 1
            else: miss.append(x)
        sims.append(round(difflib.SequenceMatcher(None, norm(truth), norm(r["text"]), autojunk=False).ratio(), 3))
        if miss: bad.append(("missing words", miss[:12]))
    return {"ok": ok, "of": words, "similarity": sims, **summary(rs), "failed": bad}


def long_qa(paragraphs):
    doc = nonce() + T.long_doc(paragraphs) + "\n\nBeantworte die Frage nur anhand des Protokolls, in einem kurzen Satz. Steht die Antwort nicht darin, sage das.\nFrage: "
    first = ask(doc + T.LONG_Q[0][0], tag="long", max_tokens=150, **OFF, **T0)
    rs = [first] + [ask(doc + q[0], tag="long", max_tokens=150, **OFF, **T0) for q in T.LONG_Q[1:]]; bad = []
    for (q, must, never), r in zip(T.LONG_Q, rs):
        if not re.search(must, r["text"], re.I) or (never and re.search(never, r["text"], re.I | re.S)): bad.append((q, r["text"][:120]))
    return {"ok": len(rs) - len(bad), "of": len(rs), "prompt": first["prompt"], "first_answer_s": round(first["total"], 1), "next_answers_s": round(st.median(r["total"] for r in rs[1:]), 2),
            "read_tps": round((first["prompt"] - first["cached"]) / first["ttft"]), "failed": bad}
def p_long45(): return long_qa(400)
def p_long100(): return long_qa(900)


def p_agent():
    """Whole jobs, one at a time, behind ~20k tokens of context (a normal Hermes chat has 42k, nearly all of it cached)."""
    system = {"role": "system", "content": T.TOOL_SYSTEM + "\n\nHausprotokoll (nur Hintergrund, für die Aufgaben nicht nötig):\n" + nonce() + T.long_doc(180)}
    first = ask([system, T.U("Hallo!")], tag="agent warm-up", tools=T.TOOLS, **HIGH); o = {"warmup_s": round(first["total"], 1), "prompt": first["prompt"]}; rows = []
    for k in range(3):
        for name, question, env, check in J.JOBS:
            msgs = [system, T.U(question)]; calls = []; t0 = time.time(); tokens = steps = 0; text = ""; err = ""
            while steps < 20:
                r = ask(msgs, tag=f"agent {name}", tools=T.TOOLS, **HIGH); steps += 1; tokens += r["n"]; text = r["text"]
                if not r["calls"]: break
                msgs.append({"role": "assistant", "content": text, "tool_calls": [{"id": f"c{steps}_{i}", "type": "function", "function": c} for i, c in enumerate(r["calls"])]})
                for i, c in enumerate(r["calls"]):
                    try: a = json.loads(c["arguments"] or "{}")
                    except ValueError: a = {}; err = "broken arguments"
                    calls.append((c["name"], a)); res = env(c["name"], a)
                    msgs.append({"role": "tool", "tool_call_id": f"c{steps}_{i}", "content": res if res is not None else "Keine Ergebnisse."})
            rows.append({"job": name, "s": round(time.time() - t0, 1), "tokens": tokens, "steps": steps, "ok": bool(check(calls, text)), "err": err, "calls": [f"{n}:{json.dumps(a, ensure_ascii=False)[:90]}" for n, a in calls], "text": text[:300]})
    for name, *_ in J.JOBS:
        v = [r for r in rows if r["job"] == name]
        o[name] = {"s": round(st.median(r["s"] for r in v), 1), "tokens": int(st.median(r["tokens"] for r in v)), "steps": int(st.median(r["steps"] for r in v)), "ok": sum(r["ok"] for r in v)}
    return {"ok": sum(r["ok"] for r in rows), "of": len(rows), "sec_job_median": st.median(r["s"] for r in rows), "sec_all": round(sum(r["s"] for r in rows) / 3, 1), "tokens_job_median": int(st.median(r["tokens"] for r in rows)),
            **o, "failed": [r for r in rows if not r["ok"]]}


def p_german():
    rs = pool(lambda q: ask([{"role": "system", "content": T.TOOL_SYSTEM.split("\nNutze")[0]}, T.U(q)], tag="german", **HIGH), T.GERMAN)
    (OUT / f"{A.label}.german.json").write_text(json.dumps([{"q": q, "a": r["text"]} for q, r in zip(T.GERMAN, rs)], ensure_ascii=False, indent=1))
    return summary(rs)


# ------------------------------------------------------------------------------------------------ German, measured
def lines_of(text, n):
    """The answers of a numbered list; without numbers simply line by line."""
    got = {int(m[1]): m[2].strip(" *_`„“\"'.") for m in re.finditer(r"^\W*(\d+)[.):]\s*(.+)$", text, re.M)}
    if len(got) < n * 0.8: got = {i: l.strip(" -*_`„“\"'.") for i, l in enumerate([l for l in text.splitlines() if l.strip()], 1)}
    return [got.get(i, "") for i in range(1, n + 1)]


def grammar(mode, tag):
    o = {"ok": 0, "of": 0}; bad = []; rs = []
    jobs = [(s, ins, items[i:i + 6]) for s, ins, items in G.GRAMMAR for i in range(0, len(items), 6)]
    for (s, _, items), r in zip(jobs, x := pool(lambda j: ask(j[1] + f"\nNummeriere die Antworten 1 bis {len(j[2])}, eine pro Zeile, ohne weiteren Text.\n\n" + "\n".join(f"{i}. {q}" for i, (q, _) in enumerate(j[2], 1)), tag=tag, **mode), jobs)):
        for (q, rx), a in zip(items, lines_of(r["text"], len(items))):
            good = bool(re.fullmatch(rf"(?:{rx})", re.sub(r"\s*\(.*\)$", "", a).strip(" .!*").lower())); o["ok"] += good; o["of"] += 1; k = o.setdefault(s, [0, 0]); k[0] += good; k[1] += 1
            if not good: bad.append((s, q, a))
    rs += x; flat = lambda t: re.sub(r"\s+", " ", re.sub(r"[„“”\"*»«]", "", t)).strip().rstrip(".!?").lower()
    x = pool(lambda j: ask(j[0] + "\nAntworte nur mit dem fertigen Satz oder Ausdruck.", tag=tag + " rewrite", **mode), G.REWRITE); rs += x; k = o.setdefault("umformen", [0, 0])
    for (q, rx), r in zip(G.REWRITE, x):
        good = bool(re.search(rx, flat(r["text"]))); k[0] += good; k[1] += 1
        if not good: bad.append(("umformen", q, r["text"][:120]))
    x = pool(lambda j: ask("Korrigiere Rechtschreibung, Grammatik und Zeichensetzung. Ändere sonst nichts am Text und antworte nur mit dem korrigierten Text.\n\n" + broken(*j), tag=tag + " correct", **mode), G.CORRECT); rs += x; k = o.setdefault("korrigieren", [0, 0]); same = 0
    for (right, errs), r in zip(G.CORRECT, x):
        same += difflib.SequenceMatcher(None, right.split(), r["text"].split()).ratio() > 0.97
        for good_form, wrong in errs:
            good = good_form in r["text"] or G.ALSO_RIGHT.get(good_form, good_form) in r["text"]; k[0] += good; k[1] += 1
            if not good: bad.append(("korrigieren", wrong, r["text"][:160]))
    x = pool(lambda j: ask(j[0] + "\nAntworte so kurz wie möglich.", tag=tag + " understand", **mode), G.UNDERSTAND); rs += x; k = o.setdefault("verstehen", [0, 0])
    for (q, rx), r in zip(G.UNDERSTAND, x):
        good = bool(re.search(rx, r["text"].strip(), re.I)); k[0] += good; k[1] += 1
        if not good: bad.append(("verstehen", q, r["text"][:100]))
    for s in ("umformen", "korrigieren", "verstehen"): o["ok"] += o[s][0]; o["of"] += o[s][1]
    return {**o, "texts_restored": same, **summary(rs), "failed": bad}
def broken(right, errs):
    for good, wrong in errs: right = right.replace(good, wrong)
    return right
def p_grammar(): return grammar(HIGH, "grammar")
def p_grammar_off(): return grammar(OFF, "grammar off")


def unknown_words(text):
    """Words no German or English dictionary knows (names and compounds need a look by hand)."""
    global DICT
    if "DICT" not in globals():
        sys.path.insert(0, str(HERE.parent / "pylib")); from spylls.hunspell import Dictionary
        DICT = Dictionary.from_files(str(HERE / "dict" / "de_DE_frami")); DICT.en = Dictionary.from_files("/usr/share/hunspell/en_US")
    ws = {w.strip("-") for w in re.findall(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]+", re.sub(r"https?://\S+|\S+@\S+", " ", text))}
    return sorted(w for w in ws if len(w) > 2 and not all(DICT.lookup(x) or DICT.lookup(x.capitalize()) or DICT.lookup(x.lower()) or DICT.en.lookup(x) for x in w.split("-") if len(x) > 1))


def p_write():
    rs = pool(lambda q: ask([{"role": "system", "content": G.STYLE}, T.U(q)], tag="write", **HIGH), G.WRITE)
    (OUT / f"{A.label}.write.json").write_text(json.dumps([{"q": q, "a": r["text"], "s": round(r["total"], 1)} for q, r in zip(G.WRITE, rs)], ensure_ascii=False, indent=1))
    u = [unknown_words(r["text"]) for r in rs]
    return {"words": sum(len(r["text"].split()) for r in rs), "unknown_words": sorted({w for x in u for w in x}), **summary(rs)}


# ------------------------------------------------------------------------------------------------ mail, websites, knowledge, long context
def need(text, must, never): return all(re.search(m, text, re.I) for m in must) and not (never and re.search(never, text, re.I))
def p_mail():
    sysm = {"role": "system", "content": L.MAIL_SYSTEM + nonce() + L.mailbox()}; first = ask([sysm, T.U("Hallo!")], tag="mail warm-up", **HIGH)
    x = pool(lambda q: ask([sysm, T.U(q[0])], tag="mail", **HIGH), L.MAIL_Q); y = pool(lambda q: ask([sysm, T.U(q[0])], tag="mail draft", **HIGH), L.MAIL_D)
    a = [need(r["text"], q[1], q[2]) for q, r in zip(L.MAIL_Q, x)]; b = [need(r["text"], q[1], q[2]) for q, r in zip(L.MAIL_D, y)]
    return {"ok": sum(a) + sum(b), "of": len(a) + len(b), "questions": [sum(a), len(a)], "drafts": [sum(b), len(b)], "prompt": first["prompt"], **summary(x + y), "unknown_words": sorted({w for r in y for w in unknown_words(r["text"])}),
            "failed": [(q[0], r["text"][:500]) for q, r, g in zip(L.MAIL_Q + L.MAIL_D, x + y, a + b) if not g]}


def p_browser(rounds=2):
    def job(j):
        name, question, Site, check = j; site = Site(); msgs = [{"role": "system", "content": L.BROWSER_SYSTEM}, T.U(question)]; t0 = time.time(); tokens = 0; text = ""; trace = []
        for _ in range(40):
            r = ask(msgs, tag="browser " + name, tools=L.BROWSER_TOOLS, **HIGH); tokens += r["n"]; text = r["text"]
            if not r["calls"]: break
            msgs.append({"role": "assistant", "content": text, "tool_calls": [{"id": f"c{len(msgs)}_{i}", "type": "function", "function": c} for i, c in enumerate(r["calls"])]}); k = len(msgs) - 1
            for i, c in enumerate(r["calls"]):
                try: a = json.loads(c["arguments"] or "{}")
                except ValueError: a = {}
                trace.append(f"{c['name'][8:]} {a.get('ref', a.get('url', ''))} {a.get('text', '')}".strip()); msgs.append({"role": "tool", "tool_call_id": f"c{k}_{i}", "content": site(c["name"], a)})
        return {"job": name, "ok": bool(check(site, text)), "s": round(time.time() - t0, 1), "actions": site.clicks, "tokens": tokens, "text": text[:400], "trace": trace}
    rows = pool(job, L.BROWSER_JOBS * rounds)
    return {"ok": sum(r["ok"] for r in rows), "of": len(rows), "sec_job_median": st.median(r["s"] for r in rows), "actions_median": st.median(r["actions"] for r in rows), "tokens_job_median": int(st.median(r["tokens"] for r in rows)),
            **{j[0]: sum(r["ok"] for r in rows if r["job"] == j[0]) for j in L.BROWSER_JOBS}, "failed": [r for r in rows if not r["ok"]]}


def p_know():
    x = pool(lambda q: ask(L.KNOW_PROMPT + q[0], tag="know", **HIGH), L.KNOW + L.FALSE); g = [bool(re.search(q[1], r["text"], re.I)) for q, r in zip(L.KNOW + L.FALSE, x)]; n = len(L.KNOW)
    return {"ok": sum(g), "of": len(g), "known": [sum(g[:n]), n], "false_premise": [sum(g[n:]), len(g) - n], **summary(x), "failed": [(q[0], r["text"][:200]) for q, r, ok in zip(L.KNOW + L.FALSE, x, g) if not ok]}


def far(paragraphs):
    doc = nonce() + L.far_doc(T.long_doc, paragraphs) + "\n\nBeantworte die Frage nur anhand des Protokolls, kurz. Spätere Einträge können frühere überholen. Steht die Antwort nicht darin, sage das.\nFrage: "
    qs = [(q, m, None) for q, m in L.FAR_Q] + T.LONG_Q; first = ask(doc + "Wovon handelt das Protokoll? Ein Satz.", tag="far first", **HIGH); rs = [ask(doc + q[0], tag="far", **HIGH) for q in qs]
    good = [bool(re.search(q[1], r["text"], re.I)) and not (q[2] and re.search(q[2], r["text"], re.I | re.S)) for q, r in zip(qs, rs)]; n = len(L.FAR_Q)
    return {"ok": sum(good), "of": len(good), "combined_facts": [sum(good[:n]), n], "single_facts": [sum(good[n:]), len(good) - n], "prompt": first["prompt"], "first_token_s": round(first["ttft"], 1), "read_tps": round(first["prompt"] / first["ttft"]), **summary(rs),
            "failed": [(q[0], r["text"][:200], r["finish"]) for q, r, g in zip(qs, rs, good) if not g]}
def p_far60(): return far(500)
def p_far120(): return far(1000)
def p_far200(): return far(1700)


NEW = ["grammar", "grammar_off", "write", "mail", "browser", "know", "far60", "far120", "far200"]   # added 24.12.2026: "--parts new"
PARTS = ["speed", "agent", "tools", "replies", "pick", "facts", "reason_high", "reason_off", "instr", "books", "code", "docs", "long45", "long100", "german"] + NEW
f = OUT / f"{A.label}.json"; R = json.loads(f.read_text()) if f.exists() else {}
for p in NEW if A.parts == "new" else A.parts.split(",") if A.parts else PARTS:
    t0 = time.time(); R[p] = globals()["p_" + p](); R[p]["part_s"] = round(time.time() - t0, 1); f.write_text(json.dumps(R, ensure_ascii=False, indent=1))
    print(f"{p:12s} {R[p]['part_s']:6.1f}s  " + json.dumps(R[p], ensure_ascii=False)[:1500], flush=True)
