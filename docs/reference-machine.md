# Reference machine

The kit was built and measured on this machine. Numbers in the component READMEs refer to it.

| Part | Value |
|---|---|
| GPU | NVIDIA RTX 3090, 24 GB, PCIe Gen3 x16, driver 580 / CUDA 13 |
| CPU | AMD Ryzen 7 5800X3D (8 cores / 16 threads) |
| RAM | 32 GB (31 GiB usable) |
| Disk | 240 GB SATA SSD for Linux (tight: models ~35 GB, Docker images, Paperless) |
| OS | Ubuntu 24.04, Docker 29 + compose plugin, headless (`multi-user.target`) |

## Who uses what

Only Qwen4 is on the GPU. Everything else runs on the CPU on purpose, so the GPU keeps its whole
memory for the model and its context.

| Workload | Where | Memory (measured) |
|---|---|---|
| Qwen4-35B-A3B, UD-IQ4_XS, 262k context, MTP, vision (ninfer-all) | GPU | ~23.9 GB VRAM; container ~9.6 GiB RAM |
| n-gram draft table (4-bit, 10.7 GiB) locked in RAM | RAM (page cache, mlock) | 10.7 GiB |
| Embeddings harrier-oss-v1-0.6b Q8_0 (llama.cpp) | CPU | ~0.45 GiB |
| Hindsight API + Postgres/pgvector | CPU | ~0.6 GiB |
| Hermes (incl. local Whisper turbo STT when transcribing) | CPU | ~0.6 GiB idle, 4 GiB limit |
| KittenTTS 2 mini (int8 ONNX) | CPU | small (~80 MB model) |
| PaddleOCR + archive validator (archivki), on demand | CPU | ~20 MB idle, 1.3–2.5 GiB while reading |
| Paperless-ngx (+ Redis, Postgres) | CPU | ~0.5 GiB |
| Shared Chromium (+ viewer) | CPU | ~0.3 GiB |
| Home Assistant + Matter server | CPU | ~0.2 GiB |
| signal-cli, voice proxy, mail, freigabe, SearXNG | CPU | < 0.1 GiB each |

Idle: about 7 GB RAM available with the n-gram table locked. The table lock releases itself when
`MemAvailable` drops under 1 GiB and re-locks later (see `components/inference-ninfer`).

## Adapting to other hardware

- **Different GPU / less VRAM**: only `components/inference-ninfer` changes (model file, context length).
  Set Hermes `model.context_length` to what the server really serves. Hermes refuses less than 64k.
- **Less RAM**: drop the n-gram table lock (`--ngram-residency disk` without the lock sidecar) and accept
  slower first tokens when the table is not in the page cache. Run archivki only when RAM is free.
- **RTX 5090 / DGX Spark**: upstream NInfer supports them directly. ninfer-all is the fork that also
  builds for the 3090.
- **No GPU**: not supported by this kit. The agent needs a strong tool-calling model with ≥64k context.

## Host settings this setup relies on

See `components/host`. In short: headless by default, because a running desktop takes the VRAM headroom
Qwen4 needs at startup. User services keep running without a login (`loginctl enable-linger`). Static DNS
in `/etc/resolv.conf` for containers. Suspend only through systemd when the NVIDIA driver preserves VRAM.
