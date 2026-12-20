#!/usr/bin/env python3
"""Measure Hindsight retrieval for your own questions: where does the memory that answers each question end up?

  python3 -I run_eval.py --questions questions.local.py --mode server      # what Hindsight returns as-is
  python3 -I run_eval.py --questions questions.local.py --mode pipeline    # qwen_pick: rewrite -> 1 recall -> Qwen4 pick
  python3 -I run_eval.py --questions questions.local.py --mode server --arms   # + rank of the answer in each search arm

Read-only: recall requests and one-shot model calls only (nothing is retained). Scores per set: answer ranked
first, in the top 5, found at all, and MRR (mean of 1/rank). Run it before and after every retrieval change.
"""
import argparse, importlib.util, re, statistics, sys, time
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hindsight_client import recall  # noqa: E402


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def rank(texts, gold: str):
    rx = re.compile(gold, re.I)
    return next((i + 1 for i, t in enumerate(texts) if rx.search(re.sub(r"\s+", " ", t))), None)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", default=str(HERE / "questions.example.py"))
    ap.add_argument("--mode", choices=("server", "pipeline"), default="pipeline")
    ap.add_argument("--qwen-pick", default=str(HERE.parent / "qwen_pick.py"), help="path to qwen_pick.py")
    ap.add_argument("--llm", default="http://127.0.0.1:8000/v1/chat/completions", help="model endpoint from the host")
    ap.add_argument("--top", type=int, default=50, help="server mode: how many results count")
    ap.add_argument("--arms", action="store_true", help="server mode: show the answer's rank per search arm")
    a = ap.parse_args()

    q = load(Path(a.questions), "questions")
    qp = load(Path(a.qwen_pick), "qwen_pick")
    qp.LLM_URL = a.llm
    cases = [("direct", m, g, []) for m, g in getattr(q, "DIRECT", [])]
    cases += [("connecting", m, g, []) for m, g in getattr(q, "CONNECTING", [])]
    cases += [("followup", m, g, h) for h, m, g in getattr(q, "FOLLOWUPS", [])]

    res, times = {}, []
    for kind, msg, gold, hist in cases:
        t0 = time.time()
        if a.mode == "server":
            r = recall(msg, trace=a.arms)
            texts = [x["text"] for x in r["results"]][: a.top]
            extra = ""
            if a.arms:
                arms = {x["method_name"]: [y["text"] for y in x["results"]] for x in r["trace"]["retrieval_results"]}
                extra = " | arms " + " ".join(f"{k} {rank(v, gold) or '-'}" for k, v in arms.items())
        else:
            history = [(qp.OWNER_NAME if who == "<OWNER_NAME>" else qp.ASSISTANT_NAME if who == "<ASSISTANT_NAME>" else who, t)
                       for who, t in hist]
            rw = qp.rewrite(msg, history)
            found = [SimpleNamespace(text=x["text"]) for x in recall(f"{msg}\n{rw}" if rw else msg)["results"]][: qp.CANDIDATES]
            chosen, how = qp.pick(msg, rw or msg, found)
            texts = [c.text for c in chosen]
            extra = f" | {how}, {len(chosen)} of {len(found)} | rewrite: {rw[:60]!r}"
        times.append(time.time() - t0)
        r_ = rank(texts, gold)
        res.setdefault(kind, []).append(r_)
        print(f"{kind:10} rank {r_ or '-':>3}  {time.time() - t0:5.2f}s  {msg[:50]!r}{extra}", flush=True)

    print()
    allv = []
    for kind, v in res.items():
        allv += v
        n = len(v)
        print(f"{kind:10} first {sum(r == 1 for r in v)}/{n}  top5 {sum(bool(r and r <= 5) for r in v)}/{n}  "
              f"found {sum(bool(r) for r in v)}/{n}  MRR {sum(1 / r for r in v if r) / n:.2f}")
    n = len(allv)
    if n:
        print(f"{'ALL':10} first {sum(r == 1 for r in allv)}/{n}  MRR {sum(1 / r for r in allv if r) / n:.2f}  "
              f"median {statistics.median(times):.2f}s per question")


if __name__ == "__main__":
    main()
