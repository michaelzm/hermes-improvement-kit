# HyperQwen: the previous server, kept as rollback

[HyperQwen](https://github.com/syv-ai/HyperQwen) (patched vLLM, Docker) served Qwen4-35B-A3B on the same
RTX 3090 before ninfer-all (tested at upstream commit `055c7de`). It is not part of this kit; this page lists
the local changes that made it work for Hermes, in case you go back or run it on a GPU ninfer-all lacks.

Switch: `$HOME/ninfer-all/use-hyperqwen` (stops ninfer, starts HyperQwen from `$HOME/HyperQwen/qwen4`, sets
Hermes' `model.context_length` from the preset's `MML`, restarts Hermes). Back: `use-ninfer`.

## Why ninfer-all replaced it

| | HyperQwen (vision preset) | ninfer-all |
|---|---|---|
| Context per request | 131,072 | 262,144 |
| MTP drafting together with image input | no (choose one: `vision` or `text` preset) | yes |
| German prose decode | 142-170 tok/s | 208-231 tok/s |
| Startup | ~4 min | ~47 s |

Note: upstream NInfer (github.com/Neroued/ninfer) builds only for RTX 5090 / DGX Spark; the 3090-capable fork
is iamwavecut/ninfer-all (GGUF-style quants such as UD-IQ4_XS).

## Local tweaks we applied to HyperQwen (all in `qwen4/.env` presets and `docker-compose.override.yml`)

- **Two presets, switched by a small script** (`qwen4-mode vision|text`): `vision` = image tower, no MTP,
  `MODE=conc`, `MML=131072`, `SEQS=2`, `KVM=2150000000`, `--enable-prefix-caching` (Hermes resends the whole
  conversation every turn) with the GDN state in bf16 (`HQ_GDN_STATE_INT8=0`, int8 state cannot prefix-cache;
  the variable had to be passed through in the override). `text` = MTP, no images, `MODE=agent`,
  `MML=81920`, `KVM=1900000000`; images then go to a CPU OCR service. Hermes needs at least 64k context.
- **`VISION_MAX_PIXELS=1048576`** (~1 MP). The default 2,097,152 crashed the vision encoder with CUDA OOM on
  full-page photos; the dead engine kept answering `/v1/models` while chat requests failed.
- **Sampling defaults**: `--override-generation-config {"temperature":0.7,"top_p":0.8,"top_k":20}`. Hermes
  sends no temperature; the model's generation_config (temperature 1.0) plus forced non-CJK fallbacks produced
  garbled German words ("Warenkorfishmen").
- **`NO_CJK=1`**: bans Chinese/Japanese/Korean tokens (owner writes only German/English).
- **`--default-chat-template-kwargs {"preserve_thinking":false}`**: the same runaway-thinking fix as
  `chat_template.jinja` here. With it on, old reasoning (78-136k chars) was resent every turn.
- **KV headroom**: CUDA-graph capture at startup needs more VRAM than steady state shows. Keep at least
  ~0.5 GB free; `KVM=2.25 GB` crashed, 2.15 GB worked only with the desktop off (a desktop session takes
  ~0.2 GB; after one reboot it crash-looped 18 times at 23.05 GiB free and started at 23.06).
- **n-gram table lock**: same sidecar idea as `ngram_lock.py` here (20.5 GB table; ~230 tok/s cached vs ~80
  from a SATA SSD).
- **Override additions**: publish `172.17.0.1:8000` for containers; explicit `dns:` entries when the host's
  `/etc/resolv.conf` is not usable by Docker.

The watchdog in `watchdog/` works for both servers (it checks the vLLM log only when HyperQwen runs).
