# embeddings

> A multilingual (German/English) embedding model on the CPU, OpenAI-compatible on :8091, shared by the
> agent's long-term memory (Hindsight) and the document archive (Paperless AI).

## Why
The GPU is fully used by Qwen4 (`inference-ninfer`), so embeddings run on the CPU. A 0.6B model is fast enough
there: ~50-80 ms per query, ~350 tokens/s when indexing, ~0.45-1 GB RAM.

Model: [microsoft/harrier-oss-v1-0.6b](https://huggingface.co/microsoft/harrier-oss-v1-0.6b) (MIT), MTEB
multilingual v2 69.0 versus 64.3 for Qwen3-Embedding-0.6B, which it replaced on 2026-12-20. No GGUF was
published, so `convert.sh` converts the official safetensors with llama.cpp's `convert_hf_to_gguf.py` to Q8_0;
the result matches the transformers reference at cosine 0.9998-0.9999.

How the model wants to be used (from its model card, all followed here):
- **Queries** get an instruction prefix: `Instruct: <task>\nQuery: <text>`. **Documents get none.**
- Last-token pooling, L2-normalised, 1024 dimensions, cosine similarity.
- Prefix used by the memory: `Instruct: Given a question or message, retrieve the stored memories that are relevant to it\nQuery: `

## Depends on
- `host` (Docker). No GPU. 6 CPU threads (of 16 on the reference Ryzen 7 5800X3D), limit 1.5 GB RAM.
- Consumers: `memory-hindsight` (embeddings + query prefix), `archive-paperless` (Paperless AI search index).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `compose.yaml` | `$HOME/embeddings/compose.yaml` | container `embed`, llama.cpp server, ports 127.0.0.1/172.17.0.1:8091 |
| `convert.sh` | `$HOME/embeddings/convert.sh` | builds `models/harrier-oss-v1-0.6b-Q8_0.gguf` (~640 MB) in throwaway containers |
| `check_vs_reference.py` | `$HOME/embeddings/` | one-off: GGUF output vs transformers (cosine) |
| `optional-recall-service/` | `$HOME/embeddings/optional-recall-service/` | the older SQLite recall store (inactive, see Configuration) |

On the reference machine this lived in `~/recall` together with the optional recall service; the container
name `embed` and port 8091 are what the consumers rely on, not the folder.

## Install
```bash
# from this folder (components/embeddings)
mkdir -p ~/embeddings && cp compose.yaml convert.sh check_vs_reference.py ~/embeddings/ && cd ~/embeddings
sh convert.sh                       # prints the sha256; reference build: d6a186dc97a429bc...
docker compose up -d
until curl -s -m 2 localhost:8091/health | grep -q ok; do sleep 2; done; echo ready
# optional quality check against the original model (downloads CPU torch, ~1 GB, takes a few minutes):
docker run --rm --network host -v "$PWD/build:/m:ro" -v "$PWD/check_vs_reference.py:/c.py:ro" python:3.12-slim \
  sh -c 'pip -q install --index-url https://download.pytorch.org/whl/cpu torch && pip -q install transformers numpy && python -I /c.py'
rm -rf build
```
Consumer settings (set in their components):
```yaml
# Hindsight (components/memory-hindsight, compose environment)
HINDSIGHT_API_EMBEDDINGS_PROVIDER: openai
HINDSIGHT_API_EMBEDDINGS_OPENAI_BASE_URL: http://host.docker.internal:8091/v1
HINDSIGHT_API_EMBEDDINGS_OPENAI_MODEL: harrier-oss-v1-0.6b
HINDSIGHT_API_EMBEDDINGS_QUERY_PREFIX: "Instruct: Given a question or message, retrieve the stored memories that are relevant to it\nQuery: "
# Paperless-ngx (components/archive-paperless, compose environment)
PAPERLESS_AI_LLM_EMBEDDING_BACKEND: openai-like
PAPERLESS_AI_LLM_EMBEDDING_ENDPOINT: http://host.docker.internal:8091/v1
PAPERLESS_AI_LLM_EMBEDDING_MODEL: harrier-oss-v1-0.6b
PAPERLESS_AI_LLM_EMBEDDING_API_KEY: local          # any non-empty value; the server has no auth
```

## Configuration
- `--alias harrier-oss-v1-0.6b` is the model name clients send; keep it stable or the consumers' stored vectors
  are treated as another model's.
- `-c 8192 --parallel 2`: 2 slots of 4096 tokens. Memory chunks are <=~500 tokens, queries <=~600.
- **Changing the embedding model** means re-embedding everything that stored vectors:
  - Hindsight: `docker exec -e HINDSIGHT_API_EMBEDDINGS_OPENAI_MODEL=<new alias> hindsight hindsight-admin reembed --all-schemas --concurrency 2`,
    then put the new alias into Hindsight's compose and `docker compose up -d` there (run `hindsight-admin reembed --finish` if it asks for it).
  - Paperless: `docker exec paperless sh -c 'cd /usr/src/paperless/src && python3 manage.py document_llmindex rebuild'`.
  - Optional recall service: re-ingest; it re-embeds items whose chunks came from another model.
- **Optional recall service** (`optional-recall-service/`): the first memory design (SQLite + numpy vectors +
  FTS5 keywords, fused by reciprocal rank fusion, Bearer `RECALL_TOKEN`, port 8092). Replaced by Hindsight;
  kept for anyone who wants a much simpler memory. Add `compose.snippet.yaml` to the compose file and create
  `.env` from `.env.example`. Calibration learned there: keyword search needs stopword removal and half weight,
  otherwise words like "wie viel" pull unrelated hits.

## Verify
```bash
curl -s localhost:8091/health                         # {"status":"ok"}
curl -s localhost:8091/v1/models | grep -o harrier-oss-v1-0.6b
curl -s localhost:8091/tokenize -H 'Content-Type: application/json' -d '{"content":"Hallo","add_special":true}'
#   -> {"tokens":[78078,151643]}: must END with 151643 = <|endoftext|> (last-token pooling reads that position)
python3 - <<'EOF'
import json, math, urllib.request
def emb(xs):
    r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8091/v1/embeddings",
        json.dumps({"input": xs, "model": "harrier-oss-v1-0.6b"}).encode(), {"Content-Type": "application/json"}))
    out = [d["embedding"] for d in json.load(r)["data"]]
    return [[x / math.sqrt(sum(v * v for v in e)) for x in e] for e in out]
q, a, b = emb(["Instruct: Given a question or message, retrieve the stored memories that are relevant to it\nQuery: Wann wechsle ich die Reifen?",
               "Der Reifenwechsel ist für Oktober geplant.", "Die Heizung im Bad geht um 6 Uhr an."])
print("related", round(sum(x * y for x, y in zip(q, a)), 3), "> unrelated", round(sum(x * y for x, y in zip(q, b)), 3))
EOF
```
Measured: `related 0.639 > unrelated 0.466`.

## Rollback
- Stop: `docker compose stop` in `~/embeddings`. Memory recall and Paperless AI search then fail (chat still works).
- Other model: point `-m`/`--alias` at another GGUF (e.g. Qwen3-Embedding-0.6B, also last-token pooling) and
  re-embed the consumers as described under Configuration. Vectors of two models must never be mixed.

## Gotchas
- **No instruction on documents**, only on queries. Prefixing stored texts silently lowers quality.
- **Pooling must be `last`** and the tokenizer must append `<|endoftext|>` (check with `/tokenize`); mean
  pooling gives plausible-looking but worse vectors.
- **Scores are compressed**: with this model relevant and unrelated memories mostly land between ~0.50 and
  ~0.68 cosine. A fixed cut-off such as "semantic >= 0.4" filters nothing; rank, don't threshold.
- **A GGUF conversion must be checked** against the reference once (`check_vs_reference.py`): a wrong pooling or
  missing EOS token still returns vectors, just bad ones.
- **llama.cpp `:server` vs `:full`**: `convert.sh` needs the `full` image (Python converter); serving uses `server`.
