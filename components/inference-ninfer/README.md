# inference-ninfer

> Qwen4-35B-A3B on a single RTX 3090 via ninfer-all: 262k context, MTP drafting and image input at the same
> time, an OpenAI-compatible API on :8000 for Hermes and every helper service. Optional second model:
> Muse Glimmer 1.5, switched with one command, with a benchmark that measures time per finished job.

## Why
Hermes, Hindsight (memory), Paperless AI and the document reader all use one local model, `qwen4`. ninfer-all
replaced HyperQwen (patched vLLM) on 2026-12-20 because it gives MTP + vision together, doubles the context
(262,144 vs 131,072) and starts in ~47 s instead of ~4 min. Measured on the same machine (details:
`bench/RESULTS.md`): German prose 208-231 vs 142-170 tok/s, tool calls 448 vs 203, OCR-text copy 512 vs 194,
image transcription 476 vs 188, 25k prompt 3.9 vs 4.7 s to first token; all correctness checks equal.

Three fixes on top of a plain install matter for Hermes:
1. **Chat template with `preserve_thinking` off.** The template stored in the model file defaults it to
   true. Hermes resends the reasoning of every earlier turn, so old thoughts flooded the prompt (14k of a
   52k-token prompt) and caused "runaway repetition loop" cuts. `chat_template.jinja` is the stored template
   byte-for-byte with that one default flipped; measured 1,253 -> 53 prompt tokens for a turn with old reasoning.
2. **n-gram draft table locked in RAM** by a sidecar with a safety valve (`ngram_lock.py`). Uncached reads
   from a SATA SSD dropped decode to ~80 tok/s; other file reads (backup, Paperless) evict the table otherwise.
3. **Sampling and script defaults**: temperature 0.7 / top-p 0.8 / top-k 20 (Hermes sends none; higher values
   garbled German words), presence penalty 0 (better verbatim OCR copying), CJK scripts banned.

## Depends on
- `host` (Docker, NVIDIA driver with CUDA 13 support + nvidia-container-toolkit, user linger for the watchdog timer).
- GPU: 24 GB (RTX 3090 tested). ninfer's static plan takes ~23.8 of 24.6 GB, so **nothing else runs on the GPU**:
  embeddings, TTS, STT and OCR are CPU services in this kit. No desktop session while Qwen4 starts.
- RAM: 31 GB host tested (budget below). Disk: ~33 GB for the model files.
- Consumers (install later): `hermes-core`, `memory-hindsight`, `archive-paperless` reach it as
  `http://host.docker.internal:8000/v1`, model `qwen4`.

### RAM / VRAM budget (reference machine, everything running, idle)
| Item | RAM |
|---|---|
| `ninfer-qwen4` container (incl. 5.8 GiB pinned sparse-attention KV, 2 GiB prompt cache) | 9.6 GiB |
| n-gram table, locked in the page cache by `ninfer-ngram-lock` | 10.7 GiB |
| Everything else (Hermes, Hindsight + DB, embeddings, Paperless, browser, HA, Signal, TTS, ...) | ~3 GiB |
| MemAvailable left | ~7 GiB idle (document reader peaks at 1.3-2.5 GB) |

VRAM: ~0.3-0.7 GB free after startup. With ninfer's default host caches the container took 26 GiB RAM and the
host swapped; the `--host-cache-mib` / `--media-*-mib` flags in `compose.yaml` fix that.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `compose.yaml` | `$HOME/ninfer-all/compose.yaml` | services `ninfer` (container `ninfer-qwen4`) + `ngram-lock`; every flag explained inline |
| `chat_template.jinja` | `$HOME/ninfer-all/chat_template.jinja` | for the model file with sha256 `27d44f12…`; re-create with the script below after a model update |
| `extract_chat_template.py` | `$HOME/ninfer-all/` | extracts the template from a `.ninfer` file and flips the 2 lines |
| `ngram_lock.py` | `$HOME/ninfer-all/ngram_lock.py` | mlock sidecar: unlocks below 1 GiB MemAvailable, re-locks after 10 min with 3 GiB headroom |
| `download.sh` | `$HOME/ninfer-all/download.sh` | model (UD-IQ4_XS, 20.15 GiB) + 4-bit n-gram table (10.73 GiB) from Hugging Face, sha256-checked |
| `use-ninfer`, `use-hyperqwen` | `$HOME/ninfer-all/` | start/switch servers; set Hermes' `model.context_length`; restart Hermes |
| `use-model` | `$HOME/ninfer-all/use-model` | `use-model muse`, `use-model qwen4`: switches the loaded model, Hermes' context and its thinking level (needs `components/sleep`) |
| `download-muse.sh` | `$HOME/ninfer-all/download-muse.sh` | optional: Muse Glimmer 1.5 for ninfer, sha256-checked |
| `bench/bench.py`, `bench/make_image.py`, `bench/rechnung.*` | `$HOME/ninfer-all/bench/` | same requests against any server on :8000; synthetic invoice (no real data) |
| `bench/suite/` | `$HOME/ninfer-all/bench/suite/` | model comparison: speed, tools, whole agent jobs, code, reasoning, documents, long context, German; every answer is checked |
| `bench/RESULTS.md` | — | measured numbers, Qwen4 against Muse |
| `watchdog/qwen4-watchdog.sh` | `$HOME/ninfer-all/watchdog/` | restarts a dead engine (max 3/h), writes an event for Hermes |
| `watchdog/qwen4-watchdog.service`, `.timer` | `$HOME/.config/systemd/user/` | every 2 min, first run 10 min after boot |
| `watchdog/qwen4_watch.py` | `$HOME/.hermes/scripts/qwen4_watch.py` | Hermes cron script (no LLM): tells the owner on Signal, in German |
| `hyperqwen-alternative.md` | — | the previous server and its tweaks (rollback) |

No secrets: the API is unauthenticated and bound to `127.0.0.1` and the Docker bridge gateway `172.17.0.1` only.

## Install
```bash
# 1. files (run from this folder, components/inference-ninfer)
mkdir -p ~/ninfer-all/models ~/ninfer-all/bench ~/ninfer-all/watchdog
cp compose.yaml chat_template.jinja extract_chat_template.py ngram_lock.py download.sh download-muse.sh use-ninfer use-hyperqwen use-model ~/ninfer-all/
cp -r bench/bench.py bench/make_image.py bench/rechnung.txt bench/rechnung.png bench/suite ~/ninfer-all/bench/
cp watchdog/qwen4-watchdog.sh ~/ninfer-all/watchdog/
chmod +x ~/ninfer-all/{download.sh,download-muse.sh,use-ninfer,use-hyperqwen,use-model} ~/ninfer-all/watchdog/qwen4-watchdog.sh

# 2. model files (33 GB, resumable; ends with "OK" twice from sha256sum)
~/ninfer-all/download.sh

# 3. chat template: must match the model file. Re-create it and compare with the shipped one
cd ~/ninfer-all && python3 -I extract_chat_template.py models/Qwen4-35B-A3B-UD-IQ4_XS-ninfer-v3.ninfer > /tmp/tpl.jinja \
  && cmp /tmp/tpl.jinja chat_template.jinja && echo "template matches"     # if it differs: mv /tmp/tpl.jinja chat_template.jinja

# 4. start (no desktop session on the GPU!). First start, Hermes not installed yet:
docker compose up -d && docker logs -f ninfer-qwen4     # ready after ~47 s ("listening" / first request works)
#    Later, and when switching from HyperQwen:  ~/ninfer-all/use-ninfer   (also sets Hermes' context and restarts it)

# 5. watchdog (needs linger: loginctl enable-linger $USER, see components/host)
cp watchdog/qwen4-watchdog.service watchdog/qwen4-watchdog.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now qwen4-watchdog.timer
```
After `hermes-core` and `signal` are installed, add the reporter:
```bash
cp watchdog/qwen4_watch.py ~/.hermes/scripts/
docker exec -u hermes hermes hermes cron create "every 10m" --name "Modell-Wächter" \
  --script qwen4_watch.py --no-agent --deliver signal
```

## A second model: Muse Glimmer 1.5
Both models stay on disk, one is loaded. Clients never change: they keep calling `:8000` with any model name, and the gate of the
[sleep controller](../sleep) sends the request to the active one and starts it on demand.

```bash
~/ninfer-all/download-muse.sh          # once
~/ninfer-all/use-model muse            # Hermes: context 262,144, thinking "low"
~/ninfer-all/use-model qwen4           # Hermes: context 262,144, thinking "high"
~/ninfer-all/use-model                 # which one is active?
```

**Which one?** Measured on the same card with [`bench/suite`](bench/suite) (tables in [`bench/RESULTS.md`](bench/RESULTS.md)):

- **Muse understands and writes better.** Everyday German, blind: 26 of 40 votes, and at temperature 0.3 a quarter of Qwen4's language errors. Jobs on websites 20 of 20
  (Qwen4 16), agent jobs 15 of 15 (Qwen4 13).
- **Qwen4 is faster at everything**: it reads a prompt 5 times and writes 2 to 4 times as fast. That matters for the hundreds of small requests helpers send, for book spines
  and scanned letters (4 times as fast), and for the first answer after the model was unloaded (about 35 s sooner with a 40k prompt).
- **Level:** strict grammar, mail, general knowledge, photos (with thinking), and finding facts in 60k, 120k and 200k tokens (16 of 16 each).
- **Settings for Muse:** thinking `low` (`high` takes 5 times as long and got no better) and temperature 0.3 (the release's 1.0 lets English words into German).
- For questions about photos leave thinking on with either model.

So: Muse when the assistant's understanding and its German matter most and a few more seconds do not; Qwen4 for a snappy assistant or lots of photos and documents.

## Configuration
- Hermes (`components/hermes-core`): provider `custom`, `base_url: http://host.docker.internal:8000/v1`,
  model `qwen4`, `model.context_length: 262144`, `agent.reasoning_effort: high`. Qwen4 accepts only
  `off|low|high|xhigh`; Hermes' default `medium` is rejected.
- Context: `--max-context 262144` per request, `--max-concurrency 2` (the chat and a background job such as the
  document reader run in parallel). `use-ninfer` copies `--max-context` into Hermes.
- Images: `--vision-max-merged 1024` caps an image at ~1 MP (1 token per 32x32 px). Callers that need more
  detail (the document reader) cut pages into strips.
- Small helper calls (memory rewrite/pick, Paperless AI) send `chat_template_kwargs: {"enable_thinking": false}`.
- Updating ninfer-all: `docker pull ghcr.io/iamwavecut/ninfer-all:cuda13.4`, put the new digest into `image:`,
  `docker compose up -d`, run `bench/suite/suite.py new --parts speed,tools,agent` and compare with `bench/RESULTS.md`.
- Updating the model: download the new file, re-run `extract_chat_template.py` (step 3); if it stops with
  "expected exactly one line", the template changed: read it and flip the `preserve_thinking` default by hand.

## Verify
```bash
curl -s localhost:8000/v1/models        # {"data":[{"id":"qwen4", "context_length":262144, ...}]}
curl -s localhost:8000/v1/chat/completions -H 'Content-Type: application/json' \
  -d '{"model":"qwen4","max_tokens":20,"messages":[{"role":"user","content":"Sag Hallo."}],"chat_template_kwargs":{"enable_thinking":false}}'
docker logs ninfer-ngram-lock | tail -1   # "locked 10.7 GiB in RAM ..."
systemctl --user list-timers | grep qwen4-watchdog
```
Template fix (old reasoning must NOT reach the prompt):
```bash
python3 - <<'EOF'
import json, urllib.request
def tokens(extra):
    msgs = [{"role": "user", "content": "Hi"},
            {"role": "assistant", "content": "Hallo!", "reasoning_content": "denken " * 1200},
            {"role": "user", "content": "Und jetzt?"}]
    body = {"model": "qwen4", "max_tokens": 1, "messages": msgs, **extra}
    r = urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8000/v1/chat/completions",
        json.dumps(body).encode(), {"Content-Type": "application/json"}))
    return json.load(r)["usage"]["prompt_tokens"]
print("default:", tokens({}), "| preserve_thinking=true:", tokens({"chat_template_kwargs": {"preserve_thinking": True}}))
EOF
# expected (measured): default 40, preserve_thinking=true 1240
```
Speed: `python3 ~/ninfer-all/bench/bench.py check` on a quiet system; compare with `bench/RESULTS.md`.

## Rollback
- Back to HyperQwen (if installed in `$HOME/HyperQwen`): `~/ninfer-all/use-hyperqwen` (~4-5 min); see
  `hyperqwen-alternative.md`. Return with `~/ninfer-all/use-ninfer`.
- Template fix only: remove `--chat-template` and its value plus the volume line from `compose.yaml`,
  `docker compose up -d` (not recommended: brings the runaway-thinking problem back).
- Lock only: `docker compose stop ngram-lock` (table stays cached but evictable).
- Watchdog: `systemctl --user disable --now qwen4-watchdog.timer`; Hermes: `hermes cron remove <id>`.

## Gotchas
- **Flags must be `--flag value`.** `--flag=value` is "unknown argument" and the container restart-loops.
- **`--banned-script CJK` needs `--structured-output`.**
- **Presence penalty**: Qwen's non-thinking default (1.5) degrades verbatim copying (OCR correction); set 0.
- **Default host caches are huge** (8 GiB prompt cache, 1+2 GiB media): on 31 GB RAM the host swapped. `--kv-capacity`
  does NOT shrink the 5.8 GiB pinned sparse-attention KV (sized 2 x 262k).
- **n-gram table residency**: ninfer's own `--ngram-residency ram --ngram-lock` has no safety valve; use
  `disk` + the sidecar. Locked: MemAvailable ~7 GiB idle; unlocked: ~19 GiB but decode slows when backups evict it.
- **The stored chat template defaults `preserve_thinking` to true**: re-extract and flip after every model update.
- **The image's `download` command also fetches the 41 GB BF16 table**: use `download.sh`.
- **`/v1/models` answering 200 does not mean the engine works**: a dead engine keeps answering it. Probe with a
  1-token completion (the watchdog does).
- **One server per GPU.** Start/switch only via `use-ninfer` / `use-hyperqwen`. A desktop session (Xorg/GNOME)
  takes VRAM the startup needs: keep the host headless (`components/host`).
- **Downloading 33 GB while a model server runs** causes memory pressure and slow answers; benchmark only on a
  quiet system.
- **German slips** ("Morgs", "Zeitplatz") are a model limit (3B active, 4-bit), equally frequent on HyperQwen.
- **Long-running conversations stay cached**: side requests (memory rewrite/pick) did not evict a 44k-token
  conversation (100 % cache hit next turn), so extra one-shot helper calls are cheap.
