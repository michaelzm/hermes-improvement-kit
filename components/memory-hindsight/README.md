# memory-hindsight

> Long-term memory for Hermes with Hindsight, fully local, and a retrieval step that actually finds the right
> memory: Qwen4 rewrites the message, one Hindsight search returns 50 candidates, Qwen4 picks up to 20.
> 0.7–1.3 s per message instead of 6–9 s, ~10 relevant memories instead of ~100.

## Why
Hermes' built-in memory is two small Markdown files (`USER.md`, `MEMORY.md`) plus keyword search over old
sessions. Hindsight (MIT, hindsight.ai) adds a real memory bank: it extracts facts from every turn with the
local LLM, links them through entities (a graph), and consolidates them into "observations".

Out of the box, recall on this hardware was the weak spot. Measured in December 2026 on a real bank (~1,350
memories, German/English) and a 27-question test set with known answers:

| Ranking of the first-stage candidates | answer first | top 5 | top 10 | MRR |
|---|---|---|---|---|
| bundled reranker hs-rerank-1 (CPU), 300 candidates | 17 | 23 | 24 | 0.72 |
| Hindsight fusion only (RRF of the arms) | 8 | 19 | 21 | 0.49 |
| semantic arm alone | 10 | 21 | 24 | 0.54 |
| keyword (BM25) arm alone | 8 | 13 | 19 | 0.38 |
| graph arm alone | 0 | 0 | 1 | 0.02 |
| hs-rerank-1 on the fusion top 30 | 19 | 25 | 26 | 0.79 |
| BAAI/bge-reranker-v2-m3 on the fusion top 30 (6 CPU threads) | 21 | 26 | 27 | 0.86 |
| **Qwen4 picks from the fusion top 30** | **24** | 25 | 26 | **0.91** |

- The reranker was also **slow**: ~5.8 s median for 300 candidates on the CPU (8.8 s with raw facts). Hermes
  gives the memory prefetch 8 s; over one week recall timed out 87 times, and then the agent got **no
  memories at all** for that message. When it did answer, ~100 memories (~4k tokens) went into the prompt,
  and for one real question the right facts sat at ranks 26–92 (the reranker had pushed the fusion's #1–#3 down
  to #30–#40).
- bge-reranker-v2-m3 was better but cost 3.7 s per question on top 30 (6.8 s on top 50). Qwen4 picking took
  0.4–0.6 s on the GPU and ranked best.
- Short follow-ups ("Stimmt nicht", "Und was sagt X?") carry no searchable content. On 9 real follow-ups the
  raw message reached MRR 0.27 (answer in the top 5 for 3/9); with a Qwen4 rewrite that uses the previous
  reply: MRR 0.74 (8/9).
- How deep must the first stage go? The answer was in the fusion top 10 for 21/27 questions, top 20 for 26/27,
  top 30 and top 50 for 27/27 → **top 50**.
- **Graph search stays on.** On 8 "connecting" questions (answer linked through a person or place, no shared
  words) the pipeline put the answer first in 4/8 with graph, 1/8 without; the graph arm alone found one answer
  at rank 12 that semantic (103) and keyword (174) missed.
- **One search, not two.** Searching "original message + rewrite" in one query keeps the owner's exact words
  (names, numbers) and the rewrite's resolved topic in the same request.
- Round-robin merging of the arms instead of Hindsight's fusion: 35/44 vs 34/44 first — no difference, kept
  Hindsight's own merge.
- Rewrite context: last 3 exchanges vs. only the previous reply: follow-ups 6/9 vs 8/9 first, back-references
  ("Wann ist der zuletzt gelaufen?" two turns after the vacuum was mentioned) 4/4 vs 3/4, and more precise
  rewrites → 3 exchanges. An unrelated chat in front of a standalone question did **not** pull it off course
  (27/35 first vs 25/35 without any history). An extra "decide first whether the message is standalone" step
  scored 42/53 vs 41/53 — noise — and was not adopted.
- Final check through the real plugin code (48 scored questions): answer first 36, top 5 42, found 44,
  MRR 0.81; 0.65–1.3 s per message (rewrite ~0.15 s, recall ~0.15 s, pick ~0.5 s).
- **No cache cost**: the rewrite and pick are separate one-shot requests; the agent's 44k-token conversation
  was still served 100 % from the model server's prefix cache on the next turn (0.17 s).

Remaining misses: answers not in the top 50 at all (two-hop questions like "the phone number of the garage near
my work"), and genuinely ambiguous follow-ups right after a topic switch.

## Depends on
- `inference-ninfer` (Qwen4 at `:8000`, used by Hindsight for fact extraction and by `qwen_pick.py`).
- `embeddings` (harrier-oss-v1-0.6b at `:8091`, OpenAI-compatible `/v1/embeddings`).
- `hermes-core` (the compose file mounts `qwen-pick-hook.sh`).
- RAM: Hindsight ~0.5 GB idle (limit 2.5 GB), Postgres ≤ 768 MB. No GPU of its own.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `compose.yaml` | `~/hindsight/compose.yaml` | hindsight + pgvector, API :8893 (127.0.0.1 + 172.17.0.1), UI :9999 (localhost) |
| `hindsight.env.example` | `~/hindsight/.env` (chmod 600) | `PG_PASSWORD`, `HINDSIGHT_API_KEY`, `HINDSIGHT_UI_ACCESS_KEY` |
| `plugin-config.example.json` | `~/.hermes/hindsight/config.json` (chmod 600) | Hermes plugin settings; holds the API key |
| `bank-config.sh` | run once | per-bank settings: reranking off, graph on |
| `qwen_pick.py` | `~/.hermes/hindsight/qwen_pick.py` | rewrite + one recall + Qwen4 pick; set `OWNER_NAME`, `ASSISTANT_NAME` |
| `qwen-pick-hook.sh` | `~/hermes/qwen-pick-hook.sh` | appends the loader block to the plugin; runs at every container start |
| `backfill_hermes.py` | `~/hindsight/backfill_hermes.py` | optional: import existing chats from `state.db` |
| `eval/` | anywhere | measure retrieval on your own questions (read-only) |

## Install
1. Secrets and stack:
   ```bash
   mkdir -p ~/hindsight && cp components/memory-hindsight/{compose.yaml,backfill_hermes.py} ~/hindsight/
   cp components/memory-hindsight/hindsight.env.example ~/hindsight/.env && chmod 600 ~/hindsight/.env
   # fill each value with: openssl rand -hex 24
   cd ~/hindsight && docker compose up -d && curl -s -o /dev/null -w '%{http_code}\n' localhost:8893/health   # 200
   ```
2. Hermes plugin (catalog, pinned to the tested commit) and its Python dependencies:
   ```bash
   docker exec -u hermes hermes hermes plugins install hindsight --ref 0aca9f80ec87237756c445ac27bf9e5affdc67fe --yes-deps
   docker exec -u hermes hermes hermes pm install          # in Docker the deps need this; they persist in ~/.hermes/installs
   ```
3. Plugin config (local-only!): copy `plugin-config.example.json` to `~/.hermes/hindsight/config.json`,
   `chmod 600`, put the `HINDSIGHT_API_KEY` value into `"api_key"`, replace the placeholders in `retain_context`.
   Add `HINDSIGHT_MODE=local_external` to `~/.hermes/.env` and keep the `extra_hosts` lines in
   `components/hermes-core/compose.yaml` that send `api.hindsight.*` to 127.0.0.1.
4. `docker exec -u hermes hermes hermes config set memory.provider hindsight`.
5. Recall step: set `OWNER_NAME` / `ASSISTANT_NAME` at the top of `qwen_pick.py`, then
   ```bash
   cp components/memory-hindsight/qwen_pick.py ~/.hermes/hindsight/
   cp components/memory-hindsight/qwen-pick-hook.sh ~/hermes/ && chmod +x ~/hermes/qwen-pick-hook.sh
   sh ~/hermes/qwen-pick-hook.sh ~/.hermes            # adds the block now; the compose mount re-adds it after updates
   ```
6. Reranker off: `sh components/memory-hindsight/bank-config.sh` (the compose file already sets
   `HINDSIGHT_API_RERANKER_PROVIDER: rrf`, so the reranker model is not even loaded).
7. Restart Hermes: `cd ~/hermes && docker compose up -d` (recreates the container with the hook mount).
8. Optional: import past chats: `python3 -I ~/hindsight/backfill_hermes.py --sources signal`.

## Configuration
- `qwen_pick.py` constants: `CANDIDATES = 50`, `PICK_MAX = 20`, `FALLBACK = 10` (used when the pick is empty or
  fails), `HISTORY_EXCHANGES = 3`, `REWRITE_TIMEOUT = 3.0`, `PICK_TIMEOUT = 4.0` (Hermes allows the whole
  prefetch 8 s). The measured runs used the owner's real first name in the prompts.
- Plugin settings that matter: `recall_sync: true` (recall for the *current* message, not the previous one),
  `recall_types: observation`, `mirror_builtin_memory: true` (USER.md/MEMORY.md edits are retained too — they
  carry the agent's own "connecting dots"), `retain_context` (one line telling the extractor who is talking).
- `recall_min_scores.semantic: 0.4` is effectively off: harrier's cosine scores sit between ~0.50 and ~0.68 for
  everything, so the cutoff never removes anything. Relevance is decided by the Qwen4 pick.
- Server: `HINDSIGHT_API_LLM_MAX_CONCURRENT: 1` (extraction shares the GPU with the chat),
  `HINDSIGHT_API_LLM_EXTRA_BODY` turns thinking off, `..._ENFORCE_SCHEMA: true` (JSON via structured output),
  `HINDSIGHT_API_EMBEDDINGS_QUERY_PREFIX` = harrier's instruction format (queries only, documents get none).
- Bank settings in force: `enable_reranking=false`, `enable_graph_retrieval=true`, `enable_observations=true`,
  `retain_extraction_mode=concise`. Hindsight's consolidation never used the reranker (it merges with
  round-robin "interleave"), so turning it off changes only recall.
- Secrets: `HINDSIGHT_API_KEY` lives in `~/hindsight/.env` and `~/.hermes/hindsight/config.json` only.

## Verify
```bash
curl -s -o /dev/null -w '%{http_code}\n' localhost:8893/health                   # 200
docker logs hindsight 2>&1 | grep -i "Reranker: RRF passthrough"                 # model not loaded
docker exec -u hermes hermes hermes memory status                                # hindsight available
grep -c hindsight_qwen_pick ~/.hermes/plugins/hindsight/__init__.py               # 1
# after the next chat message:
grep qwen_pick ~/.hermes/logs/agent.log | tail -2
#   ... qwen_pick installed: rewrite + one recall (top 50) + Qwen4 pick (max 20)
#   ... qwen_pick: picked, 8 of 50 memories in 0.87s (rewrite 0.16s with 0 history msgs, recall 0.19s, pick 0.53s)
```
Measure on your own data: copy `eval/questions.example.py` to `eval/questions.local.py` (never commit it),
write 20–50 questions with regexes for the answering memory, then
`python3 -I eval/run_eval.py --questions eval/questions.local.py --mode server --arms` and `--mode pipeline`.

## Rollback
- Recall step off: remove the `qwen-pick-hook.sh` mount line from `~/hermes/compose.yaml`, delete everything from
  `# --- qwen_pick` to the end of `~/.hermes/plugins/hindsight/__init__.py`, `docker compose up -d` in `~/hermes`.
- Reranker back: in `compose.yaml` set `HINDSIGHT_API_RERANKER_PROVIDER: local` and add
  `HINDSIGHT_API_RERANKER_LOCAL_FORCE_CPU: "true"`, then PATCH the bank config
  `{"updates": {"enable_reranking": true}}` and `docker compose up -d` in `~/hindsight`.
- Memory provider off: `hermes config set memory.provider ''` (Hermes falls back to USER.md/MEMORY.md).
- Never `docker compose down -v` here: `-v` deletes the memory volume.

## Gotchas
- **`recall_indicator` defaults to true** and sends a "🧠 Hindsight — recalled N memories" line to the chat before every
  answer. The example config turns it off (as `retain_indicator`).
- **With components/sleep the model is often cold** when a message arrives. Hermes gives memory prefetch only 8 s (not
  configurable), so `qwen_pick` asks the gate (`/gate/model`) and uses search order directly while the model loads; for
  chat messages the voiceproxy holds the message until the model is up, so the full pipeline still runs.
- **The plugin defaults to Hindsight CLOUD** and reads `HINDSIGHT_API_KEY` from Hermes' env as a cloud key. Three
  guards keep it local: `"mode": "local_external"` in config.json, `HINDSIGHT_MODE=local_external` in
  `~/.hermes/.env`, and `extra_hosts` mapping `api.hindsight.*` to 127.0.0.1. Never put the key into `.env`.
- **Plugin dependencies in Docker** need `hermes pm install` (`pm repair` did nothing); they persist in
  `~/.hermes/installs`.
- **Test turns become memories.** `hermes -z "..."` is retained like a real conversation. Afterwards find the
  document (`docker exec hindsight-db psql -U hindsight -d hindsight -c "select id, created_at from documents
  order by created_at desc limit 5"`) and delete it:
  `curl -X DELETE -H "Authorization: Bearer $KEY" localhost:8893/v1/default/banks/hermes/documents/<id>`
  (removes its facts and derived observations).
- **Never call `DELETE /v1/default/banks/<bank>/memories`** — it wipes the whole bank.
- **Wrong facts are retired, not deleted**: `PATCH .../memories/<id>` with `{"state": "invalidated", "reason":
  "..."}` (reversible with `"valid"`; world/experience facts only; derived observations are re-consolidated).
- **Hindsight never deletes contradicting facts.** Corrections pile up next to the old version ("market A is
  the default" and "market B is the default"); the agent's notes (`USER.md`) and the agent's own guesses are
  retained as facts too. Consolidation in parallel batches once merged a correction *into* the wrong
  observation. See "Planned" below.
- **The hook block is lost on plugin updates** (`hermes plugins update`); the container-start hook re-adds it,
  so restart the container after an update. `grep -c hindsight_qwen_pick` must print 1.
- **Without the reranker Hindsight still re-sorts** the fused list by recency and proof count before returning
  it; the measured "fusion" numbers above used the pure fusion order from the trace. The live check (48
  questions, 36 first) uses the real API order.
- **`trace: true` returns ~1 MB per recall**; fine for evaluation, never in the live path.
- **Embeddings model swap = re-embed everything**: `docker exec hindsight hindsight-admin reembed --all-schemas`,
  restart, then `--finish`.

## Planned, not built
Two layers to keep the bank correct, agreed in design but not implemented yet:
1. **Write-time check**: on Hindsight's `retain.completed` webhook, find similar existing facts, let Qwen4
   (thinking on) judge "same / replaces / unrelated", and invalidate (reversibly, with reason and journal) what
   a new statement replaces. Plus: retain instructions so the agent's guesses are not stored as facts, and
   retiring the old copy when the agent rewrites a line of USER.md (instead of turning the copy off).
2. **Daily health agent**: a Hermes cron session that walks the bank (most-recalled memories first, with a
   cursor so it continues where it stopped), invalidates contradicted facts only (capped per run, journal +
   undo), asks the owner about unclear cases, and sends a short German start/finish message on Signal. Its own
   session must not be retained.
