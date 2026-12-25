# python3 calibrate.py [address]: can the score tell "the answer is here" from "nothing fits"? Uses the live web, about a minute.
# 15 everyday questions with a pattern the passages must contain, 10 about things that do not exist (these must come back as "weak").
import concurrent.futures as cf, json, re, sys, urllib.request
URL = (sys.argv[1:] or ["http://127.0.0.1:8102"])[0]
def post(b): return json.load(urllib.request.urlopen(urllib.request.Request(URL + "/search", json.dumps(b).encode(), {"Content-Type": "application/json"}), timeout=60))
G=[("Wer gewann 2026 den Friedensnobelpreis?","Friedensnobelpreis 2026","Pillay"),
   ("Wie hoch ist die Zugspitze?","Zugspitze Höhe","2.?962"),
   ("Wie lange muss ein weiches Ei kochen?","weiches Ei Kochzeit","Minuten"),
   ("Wann ist Ostern 2027?","Ostern 2027 Datum","28\\. März"),
   ("Was kostet das Deutschlandticket 2027?","Deutschlandticket Preis 2027","66,80"),
   ("Wer ist Bundeskanzler?","aktueller Bundeskanzler Deutschland 2026","Merz"),
   ("Wie viel wiegt ein Tesla Model Y?","Tesla Model Y Gewicht kg","1\\.?\\d{3}|2\\.?\\d{3}"),
   ("Hat dm an Silvester offen?","dm Öffnungszeiten Silvester 2026","Uhr"),
   ("Was ist besser, OLED oder QLED?","OLED oder QLED Vergleich","Schwarz"),
   ("Wie entkalke ich eine Kaffeemaschine?","Kaffeemaschine entkalken Anleitung","Zitronen|Entkalker"),
   ("Wie hoch ist der Mindestlohn?","Mindestlohn aktuell","13,90|14,60"),
   ("Which phone has the best camera right now?","best camera phone December 2026","iPhone|Pixel|Galaxy"),
   ("Wie viele Einwohner hat München?","München Einwohnerzahl","1[.,]\\d"),
   ("Was hilft gegen Schluckauf?","Schluckauf Hausmittel","Luft|Wasser"),
   ("Wann fängt die Bundesliga wieder an?","Bundesliga Rückrunde Start Januar 2027","Januar")]
B=[("Wie heißt der Bürgermeister von Quarndorf an der Zieselbach?","Bürgermeister Quarndorf Zieselbach"),
   ("Was kostet der Bosch Turbowender TX-9400?","Bosch Turbowender TX-9400 Preis"),
   ("Wer gewann 2026 den Klabuster-Preis für Lyrik?","Klabuster-Preis Lyrik 2026"),
   ("Wie schwer ist das Modell Norvik Trail 77 Pro?","Norvik Trail 77 Pro Gewicht"),
   ("Hat das Café Mondkalb in Neubrunnhausen sonntags offen?","Café Mondkalb Neubrunnhausen Öffnungszeiten"),
   ("When was the Hallenberg accord on lunar cheese signed?","Hallenberg accord lunar cheese"),
   ("Welche Note hat der Staubsauger Vexo Q3 bei Stiftung Warentest?","Vexo Q3 Staubsauger Stiftung Warentest"),
   ("Wie viele Zuschauer hatte das Finale von Tanzende Traktoren 2026?","Tanzende Traktoren 2026 Finale Zuschauer"),
   ("Wie komme ich in Zelda Ocarina an das Gummischwert?","Zelda Ocarina Gummischwert"),
   ("Was sagt der ADAC zum Reifen Taurino Snowmax 5?","ADAC Taurino Snowmax 5 Test")]
def run(x):
    d = post({"query": x[1], "question": x[0]}); text = " ".join(p for r in d["results"] for p in r["passages"]); return x, d, len(x) < 3 or bool(re.search(x[2], text))
bad = [0, 0]
with cf.ThreadPoolExecutor(2) as e:
    for x, d, ok in e.map(run, G + B):
        real = len(x) > 2; bad[0] += real and not ok; bad[1] += not real and d["evidence"] == "ok"
        print(f'{("there" if ok else "MISSING") if real else "invented":9}{d["evidence"]:5} top {d["stats"].get("top")!s:>5} step {d["stats"].get("step")} {d["stats"]["s"]:5.1f} s  {x[0]}', flush=True)
print(f"answers missing: {bad[0]} of {len(G)} | invented things taken for real: {bad[1]} of {len(B)}")
