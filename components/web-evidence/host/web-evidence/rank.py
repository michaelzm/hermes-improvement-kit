"""Which sections answer the question? A small cross-encoder reads question and section together; plain word matching (BM25) is mixed in,
because model names, error codes and numbers are matched better by letters than by meaning."""
import collections, json, math, os, re, threading
import numpy as np, onnxruntime as ort
from tokenizers import Tokenizer

MODEL = os.environ.get("MODEL_DIR", "/model")
so = ort.SessionOptions(); so.enable_cpu_mem_arena = False; so.intra_op_num_threads = int(os.environ.get("THREADS", "6")); so.add_session_config_entry("session.intra_op.allow_spinning", "0")
S = ort.InferenceSession(f"{MODEL}/model.onnx", so, providers=["CPUExecutionProvider"]); NAMES = {i.name for i in S.get_inputs()}
T = Tokenizer.from_file(f"{MODEL}/tokenizer.json"); T.no_padding(); T.enable_truncation(320, strategy="only_second"); PAD = json.load(open(f"{MODEL}/config.json")).get("pad_token_id", 0)
lock = threading.Lock()


def model(q: str, docs: list[str]) -> list[float]:
    e = T.encode_batch([(q[:700], d[:4000]) for d in docs]); order = sorted(range(len(e)), key=lambda i: len(e[i].ids)); out = [0.0] * len(e)
    for a in range(0, len(order), 16):                                   # similar lengths together: little padding
        ix = order[a:a + 16]; n = max(len(e[i].ids) for i in ix); ids = np.full((len(ix), n), PAD, np.int64); att = np.zeros((len(ix), n), np.int64)
        for r, i in enumerate(ix): ids[r, :len(e[i].ids)] = e[i].ids; att[r, :len(e[i].ids)] = 1
        with lock: lo = S.run(None, {k: v for k, v in (("input_ids", ids), ("attention_mask", att), ("token_type_ids", np.zeros_like(ids))) if k in NAMES})[0].reshape(len(ix), -1)[:, 0]
        for i, x in zip(ix, lo): out[i] = float(x)
    return out


_tok = lambda s: [w[:9] for w in re.findall(r"\w{2,}", s.lower())]        # cut to 9 letters: a cheap stand-in for German word endings


def bm25(q: str, docs: list[str]) -> list[float]:
    D = [collections.Counter(_tok(d)) for d in docs]; n = len(D); L = [sum(d.values()) for d in D]; av = sum(L) / max(n, 1) or 1; df = collections.Counter(w for d in D for w in d); Q = set(_tok(q))
    return [sum(math.log(1 + (n - df[w] + .5) / (df[w] + .5)) * d[w] * 2.2 / (d[w] + 1.2 * (.25 + .75 * l / av)) for w in Q if w in d) for d, l in zip(D, L)]


def fuse(*lists: list[float], k: int = 20) -> list[float]:
    """Reciprocal rank fusion: what several rankings put near the top wins."""
    out = [0.0] * len(lists[0])
    for s in lists:
        for r, i in enumerate(sorted(range(len(s)), key=lambda i: -s[i])): out[i] += 1 / (k + r)
    return out
