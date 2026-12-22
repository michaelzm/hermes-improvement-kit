#!/usr/bin/env python3
"""Blind comparison of two models' German texts (part "write"): which one is A and which is B changes from text to text.

    python3 blind.py make qwen4-high muse-low      writes results/blind-….html (for a person), .txt (for a judge model) and .key.json
    python3 blind.py count results/blind-….key.json 1A 2B 3= 4A …      A, B or = for "equally good"
"""
import html, json, random, re, sys
from pathlib import Path
R = Path(__file__).resolve().parent / "results"
if sys.argv[1] == "make":
    a, b = sys.argv[2:4]; x, y = (json.loads((R / f"{l}.write.json").read_text()) for l in (a, b)); r = random.Random(f"{a}|{b}"); key = {}; page = []; txt = []
    flip = [i % 2 == 0 for i in range(len(x))]; r.shuffle(flip)                       # each model is A exactly half of the time
    show = lambda t: re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", html.escape(t)).replace("\n", "<br>")
    for i, (p, q, f) in enumerate(zip(x, y, flip), 1):
        one, two = (q["a"], p["a"]) if f else (p["a"], q["a"]); key[i] = {"A": b if f else a, "B": a if f else b}
        page.append(f"<section><h2>{i}</h2><p class=q>{html.escape(p['q'])}</p><div class=t><h3>A</h3>{show(one)}</div><div class=t><h3>B</h3>{show(two)}</div></section>")
        txt.append(f"##### {i}\nAUFTRAG: {p['q']}\n\n--- A ---\n{one}\n\n--- B ---\n{two}\n")
    n = f"blind-{a}-{b}"
    (R / f"{n}.html").write_text("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>Blindtest Deutsch</title><style>body{font:16px/1.5 system-ui;margin:0 auto;max-width:1000px;padding:12px;background:#f7f4ec;color:#222}"
        "section{border-top:2px solid #c9bfa8;padding:8px 0 20px}.q{font-weight:600}.t{background:#fff;border-radius:10px;padding:4px 14px 12px;margin:10px 0}h3{margin:6px 0;color:#9a3412}@media(min-width:800px){section{display:grid;grid-template-columns:1fr 1fr;gap:0 14px}h2,.q{grid-column:1/3;margin:4px 0}}</style>"
        "<h1>Blindtest: Welches Deutsch ist besser?</h1><p>Zwei Modelle, gleiche Aufgaben. Wer A und wer B ist, wechselt. Notiere je Nummer A, B oder = (gleich gut), z. B. 1A 2B 3=</p>" + "".join(page))
    (R / f"{n}.txt").write_text("\n".join(txt)); (R / f"{n}.key.json").write_text(json.dumps(key, indent=1)); print(R / f"{n}.html")
else:
    key = json.loads(Path(sys.argv[2]).read_text()); n = {}
    for m in re.finditer(r"(\d+)\s*([ABab=])", " ".join(sys.argv[3:])):
        if m[1] in key: w = key[m[1]].get(m[2].upper(), "equal"); n[w] = n.get(w, 0) + 1
    print(n)
