"""Compare the GGUF server's embeddings with the original model in transformers (run once after convert.sh).

    docker run --rm --network host -v "$PWD/build:/m:ro" -v "$PWD/check_vs_reference.py:/c.py:ro" python:3.12-slim \
      sh -c 'pip -q install --index-url https://download.pytorch.org/whl/cpu torch && pip -q install transformers numpy && python -I /c.py'

Needs the embed container running (port 8091). Expected: cosine >= 0.999 for all three texts (measured 0.9998-0.9999).
"""
import json, urllib.request
import numpy as np, torch
from transformers import AutoModel, AutoTokenizer

texts = ["Instruct: Given a question or message, retrieve the stored memories that are relevant to it\nQuery: Welche Werkstatt nutze ich?",
         "Die Werkstatt um die Ecke hat die Winterreifen gewechselt.",
         "Die Heizkostenabrechnung für 2025 weist eine Nachzahlung aus."]
tok = AutoTokenizer.from_pretrained("/m/harrier-oss-v1-0.6b"); tok.padding_side = "left"
model = AutoModel.from_pretrained("/m/harrier-oss-v1-0.6b", torch_dtype=torch.float32).eval()
with torch.no_grad():
    batch = tok(texts, padding=True, return_tensors="pt")
    ref = torch.nn.functional.normalize(model(**batch).last_hidden_state[:, -1], dim=-1).numpy()   # last-token pooling
req = urllib.request.Request("http://127.0.0.1:8091/v1/embeddings", json.dumps({"input": texts, "model": "harrier-oss-v1-0.6b"}).encode(),
                             {"Content-Type": "application/json"})
got = np.array([d["embedding"] for d in json.load(urllib.request.urlopen(req))["data"]])
got /= np.linalg.norm(got, axis=1, keepdims=True)
print("cosine GGUF vs reference:", [round(float(x), 4) for x in (got * ref).sum(1)])
print("query->workshop", round(float(got[0] @ got[1]), 3), "| query->heating bill", round(float(got[0] @ got[2]), 3), "(first must be higher)")
