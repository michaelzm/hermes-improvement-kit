#!/usr/bin/env python3
"""Side by side: python3 compare.py qwen4-high muse-low [...]   (labels in results/; without labels: lists them)"""
import json, sys
from pathlib import Path
R = Path(__file__).resolve().parent / "results"
if len(sys.argv) < 2: sys.exit("labels: " + " ".join(sorted(p.stem for p in R.glob("*.json") if "." not in p.stem)))
L = sys.argv[1:]; D = {l: json.loads((R / f"{l}.json").read_text()) for l in L}
parts = list(dict.fromkeys(p for l in L for p in D[l])); w = max(18, *(len(l) + 2 for l in L))
print(f"{'':22s}" + "".join(f"{l:>{w}s}" for l in L)); total = {l: [0, 0] for l in L}
def cell(v, k="ok", n="of"): return f"{v[k]}/{v[n]}" if v and k in v and n in v else "-"
for p in parts:
    if not any("ok" in D[l].get(p, {}) for l in L): continue
    print(f"{p:22s}" + "".join(f"{cell(D[l].get(p)) + '  ' + (str(round(D[l][p].get('sec_median', D[l][p].get('sec_job_median', 0)), 1)) + ' s' if p in D[l] else ''):>{w}s}" for l in L))
    subs = [k for k in next(D[l][p] for l in L if p in D[l]) if isinstance(next(D[l][p] for l in L if p in D[l])[k], list) and len(next(D[l][p] for l in L if p in D[l])[k]) == 2 and all(isinstance(x, int) for x in next(D[l][p] for l in L if p in D[l])[k])]
    for k in subs: print(f"  - {k:18s}" + "".join(f"{('/'.join(map(str, D[l][p][k]))) if p in D[l] and k in D[l][p] else '-':>{w}s}" for l in L))
    if all(p in D[l] and "ok" in D[l][p] for l in L):
        for l in L: total[l][0] += D[l][p]["ok"]; total[l][1] += D[l][p]["of"]
print(f"{'all shared parts':22s}" + "".join(f"{total[l][0]}/{total[l][1]} ({100 * total[l][0] / max(1, total[l][1]):.1f} %)".rjust(w) for l in L))
