# Hermes Agent Improvement Kit: fully local, private, on one GPU

**Tested, measured improvements for [Hermes Agent](https://github.com/NousResearch/hermes-agent) (Nous Research)
running 100 % locally:** a local LLM (Qwen4-35B-A3B) on a single RTX 3090 with 262k context, long-term memory
that actually recalls the right thing, Signal as the chat app, voice in and out, a document archive, smart-home
control, human approval for risky actions, web search that hands the model the right sections instead of links, and a box that
sleeps when idle and wakes in seconds when you text it. No cloud model, no accounts with AI services: your chats, documents and
memories stay on the machine. Only what you look up goes out: the search words, never the whole question.

Every improvement is a small, documented, reversible component with an install guide, a verify step and a
rollback. The repo is **written for AI coding agents first**: hand it to Claude Code, Codex, OpenCode or Hermes
itself and say what you want.

> *"Read AGENTS.md and add the memory improvements to my Hermes."*
> *"Read AGENTS.md and make my Hermes sleep when idle."*
> *"Read AGENTS.md and set up the whole thing on my new Ubuntu box."*

![local](https://img.shields.io/badge/runs-100%25%20local-2ea44f) ![gpu](https://img.shields.io/badge/GPU-1×%20RTX%203090%2024%20GB-76b900)
![model](https://img.shields.io/badge/model-Qwen4--35B--A3B-blue) ![chat](https://img.shields.io/badge/chat-Signal-3a76f0)
![agents](https://img.shields.io/badge/written%20for-AI%20agents-8a2be2) ![license](https://img.shields.io/badge/license-MIT-green)

---

## Contents

- [Who this is for](#who-this-is-for)
- [Results (measured)](#results-measured)
- [Components](#components)
- [How it fits together](#how-it-fits-together)
- [Quick start](#quick-start)
- [FAQ](#faq)
- [Repository layout](#repository-layout)
- [Status and contributing](#status-and-contributing)
- [License](#license)

## Who this is for

- You run (or want to run) **Hermes Agent self-hosted** and want it to be fast, remember things reliably and
  stay private.
- You have **one consumer GPU** (24 GB, e.g. RTX 3090/4090) and want a **local LLM** good enough for an everyday
  personal assistant with tool calls, vision and long context.
- You want to talk to your agent over **Signal** (end-to-end encrypted) instead of a cloud messenger.
- You want an agent that can act — mail, shopping, smart home — **without being able to approve its own actions**.
- You care about **power consumption** of an always-on AI server.

Each component also works on its own: take only the memory fix, only the sleep controller, only the inference
setup.

## Results (measured)

Measured in December 2026 on the [reference machine](docs/reference-machine.md) (RTX 3090, Ryzen 7 5800X3D,
32 GB RAM, SATA SSD).

| Area | Change | Result |
|---|---|---|
| **Inference speed** | vLLM-based server → [ninfer-all](components/inference-ninfer), Qwen4-35B-A3B UD-IQ4_XS | context 131k → **262k**, MTP speculative decoding *and* vision together, German prose 142–170 → **208–231 tok/s**, tool calls 203 → **448 tok/s** |
| **Web search** | links with previews → [web-evidence](components/web-evidence): three indexes at once, sections ranked on the CPU against the whole question | same local model, 49 unseen questions (news, products, facts): **29 → 45 right**, "not found" 15 → 0; median 1.9 s per search, ~1,250 prompt tokens |
| **Second model** | [Muse Glimmer 1.5](components/inference-ninfer/bench/RESULTS.md) (dense 30B) next to Qwen4, switched with one command; a [fixed benchmark](components/inference-ninfer/bench/suite) of real assistant jobs for every later model | Muse: better German (26 of 40 blind votes), websites 20/20 vs 16/20; Qwen4: 2–5 times as fast; both find **16 of 16 facts at 200k tokens** |
| **Long chats** | chat template with `preserve_thinking` off | old reasoning no longer re-sent: a 52k prompt lost ~14k tokens; the "runaway repetition loop" cut-offs stopped |
| **Memory recall** | [Hindsight](components/memory-hindsight)'s CPU reranker → Qwen4 query rewrite + one search (top 50) + Qwen4 pick (≤ 20) | **6–9 s → 0.7–1.3 s**, no more timeouts; ~100 injected memories → ≤ 20 relevant ones; the memory with the answer ranked first for 36 of 48 test questions, in the top 5 for 42 |
| **Embeddings** | Qwen3-Embedding-0.6B → harrier-oss-v1-0.6b on the CPU | MTEB multilingual 64.3 → **69.0**, one model shared by memory and archive |
| **Voice** | local Whisper turbo (STT) + KittenTTS 2 (TTS), CPU only | voice notes in and out, no cloud; iOS-playable replies via a small proxy |
| **Idle power** | [sleep controller](components/sleep) + [ESP32 wake listener](components/esp-wake) | box suspended whenever idle; a Signal message wakes it in **~4 s**, answer in ~75 s including a cold model load |
| **Safety** | host-side approvals over Signal reactions | sending mail and shop checkout only after the owner's 👍; the agent cannot approve itself |
| **Paper archive** | photos over Signal → stack splitting → PaddleOCR + Qwen4 check → Paperless-ngx | 42 photos → 20–21 documents; uncertain pages tagged for review instead of filed wrong |
| **Home library** | [BookHawk](https://github.com/michaelzm/bookhawk): box detectors (YOLO + SAM) → Qwen4 reading full-resolution shelf pieces, matched letter by letter against library catalogues | 316 spines on four phone photos: **255 right, 0 wrong**, 54 turned into a question by picture instead of a guess, 7 unreadable for a human too; 2–5 min a photo; "do I own anything by X?" answered in ~13 s; the whole library as one file for the phone |

## Components

| Component | What you get | Needs |
|---|---|---|
| [`host`](components/host) | Headless Ubuntu base, Docker + NVIDIA runtime, private SearXNG web search, DNS/suspend fixes | Ubuntu + Docker |
| [`inference-ninfer`](components/inference-ninfer) | **Local LLM for Hermes**: Qwen4-35B-A3B on one RTX 3090, 262k context, MTP + vision, chat-template fix, OpenAI-compatible API, watchdog, rollback | 24 GB GPU |
| [`embeddings`](components/embeddings) | Multilingual CPU embeddings (harrier-oss-v1-0.6b), OpenAI-compatible | — |
| [`signal`](components/signal) | **Hermes on Signal**: signal-cli daemon + voice proxy (iOS voice notes, localized notices) | a phone number |
| [`hermes-core`](components/hermes-core) | Hermes in Docker with the config that matters for a local model: working reasoning, quiet chat, local STT/TTS, daily session reset, behaviour-rules template | inference, signal |
| [`memory-hindsight`](components/memory-hindsight) | **Long-term memory for Hermes** with Hindsight, local-only, LLM query rewrite + LLM pick instead of a slow reranker | inference, embeddings |
| [`web-evidence`](components/web-evidence) | **Fresh web knowledge for a small local model**: several search indexes at once, sections ranked by a local cross-encoder, the model gets ~3,000 characters that answer the question; warns when nothing fits | host, hermes-core |
| [`tts`](components/tts) | Local text-to-speech (KittenTTS 2) behind `/v1/audio/speech` | hermes-core |
| [`approvals-freigabe`](components/approvals-freigabe) | **Human-in-the-loop approvals**: the owner reacts 👍/👎 on a Signal card; enforced outside the agent | signal |
| [`mail`](components/mail) | Agent mailbox: read, search, draft; sending only after approval | approvals |
| [`browser`](components/browser) | Shared Chromium the agent drives via CDP and you can take over; checkout locked by browser policy | approvals |
| [`archive-paperless`](components/archive-paperless) | Paperless-ngx archive; photograph mail into Signal, get split, OCR'd, verified documents; read-only search for the agent | inference, embeddings |
| [`home-assistant`](components/home-assistant) | **Hermes + Home Assistant**: Matter/Thread heating schedule, admin plugin with validation/backup/rollback, handbook skill | hermes-core |
| [`backup`](components/backup) | Encrypted restic backup to iCloud Drive via rclone, restore procedure, watchdog | — |
| [`claude-relay`](components/claude-relay) | Optional: drive Claude Code on the server from Signal | signal |
| [`sleep`](components/sleep) | **Save power**: suspend when idle, timed wakes for cron jobs and smart-home triggers, model loaded on demand, agent can schedule its own wakes | inference, signal |
| [`esp-wake`](components/esp-wake) | Optional: an **ESP32 as a linked Signal device** that wakes the sleeping server by Wake-on-LAN within seconds; OLED status display | sleep, ESP32 |
| [`bookhawk`](components/bookhawk) | Optional: **manage your books by chat** ([own repository](https://github.com/michaelzm/bookhawk)): shelf photos → confirmed library, "do I own …?", loans, reading status, wishlist, the whole library as one HTML file on the phone | inference, signal, hermes-core |

## How it fits together

```mermaid
flowchart LR
    phone([Phone · Signal]) --> signal[signal-cli + voice proxy]
    phone -. message while asleep .-> esp[ESP32 linked device] -. Wake-on-LAN .-> box
    signal --> hermes[Hermes Agent<br/>Docker]
    signal --> freigabe[Approvals 👍/👎<br/>host-side]
    subgraph box [One Linux box · RTX 3090]
        hermes --> gate[Model gate :8000<br/>sleep controller] --> llm[Qwen4-35B-A3B<br/>ninfer-all · GPU]
        hermes --> mem[Hindsight memory] --> emb[Embeddings · CPU]
        hermes --> tts[TTS · CPU]
        hermes --> web[Web evidence · CPU<br/>SearXNG + free indexes → ranked sections]
        hermes --> paperless[Paperless-ngx]
        hermes --> ha[Home Assistant]
        hermes --> browser[Chromium · CDP]
        hermes --> mail[Mail service]
        freigabe --> mail
        freigabe --> browser
    end
```

Only the LLM uses the GPU; everything else runs on the CPU so the model keeps all 24 GB for weights and
context. Every service binds to localhost and the Docker bridge; nothing is exposed to the LAN unless a
component says so. Details, ports and trust boundaries: [docs/architecture.md](docs/architecture.md).

## Quick start

**With a coding agent (recommended):** clone the repo onto the box and tell your agent:

```text
Read AGENTS.md. I want <memory | inference | sleep | the whole setup>. Check what is already installed,
then install the matching components in order, run each Verify section and show me the results.
```

**By hand:**

1. Read [AGENTS.md](AGENTS.md) (components, install order, conventions).
2. Pick components; respect each README's *Depends on*.
3. Replace placeholders: `grep -rnoE '<[A-Z][A-Z0-9_]+>' components/<name>` (list: [docs/placeholders.md](docs/placeholders.md)).
4. Follow the component's *Install* section, then its *Verify* section. *Rollback* is always one section below.

Fresh machine install order: `host` → `inference-ninfer` → `embeddings` → `signal` → `hermes-core` →
`memory-hindsight` → `web-evidence` → `tts` → `approvals-freigabe` → `mail`, `browser` → `archive-paperless` → `home-assistant`
→ `backup` → `claude-relay` → `sleep` → `esp-wake` → `bookhawk`.

## FAQ

**Can Hermes Agent run fully local, without OpenAI or Anthropic APIs?**
Yes. Hermes talks to any OpenAI-compatible endpoint. Here it is Qwen4-35B-A3B on one RTX 3090 via ninfer-all
([inference-ninfer](components/inference-ninfer)); embeddings, speech, OCR and memory run on the CPU of the
same box.

**Which local model works best with Hermes on a 24 GB GPU?**
On this setup: Qwen4-35B-A3B (mixture of experts, ~3B active) in a 4-bit GGUF quant. It handles tool calls,
images and 262k context on one RTX 3090 at 200+ tok/s. The README explains the trade-offs (quant, MTP vs
vision, context length) and how to adapt to other GPUs.

**How do I give Hermes good long-term memory?**
Use the Hindsight memory provider, local-only, and replace its CPU reranker with an LLM rewrite + pick step
([memory-hindsight](components/memory-hindsight)). Recall drops from 6–9 s to about 1 s and the agent gets ≤ 20
relevant memories instead of ~100 loosely related ones.

**How do I give a small local model good, fresh web search?**
Don't hand it links, hand it the answer's paragraph. [web-evidence](components/web-evidence) asks several indexes at once, cuts
excerpts and pages into sections, ranks them on the CPU against the whole question and passes on about 3,000 characters with
date and source. It is the open, self-hosted counterpart to grounding APIs such as Microsoft Web IQ.

**Why does my Hermes chat get slow or loop in long conversations?**
With Qwen-style templates, old reasoning blocks are re-sent every turn. Turning `preserve_thinking` off in the
chat template removed ~14k tokens from a 52k prompt and stopped the repetition-loop cut-offs
([inference-ninfer](components/inference-ninfer), [hermes-core](components/hermes-core)).

**How do I connect Hermes Agent to Signal?**
Run signal-cli as an HTTP daemon with its own number and point Hermes' Signal adapter at it; a small proxy
makes voice replies playable on iOS ([signal](components/signal)).

**How do I stop the agent from sending mail or buying things on its own?**
Gate the action outside the agent's container. The agent can only create a request; a host service shows it
on Signal and acts only after the owner's 👍 ([approvals-freigabe](components/approvals-freigabe),
[mail](components/mail), [browser](components/browser)).

**My AI server is idle 99 % of the time. How do I cut its power draw without missing messages?**
[sleep](components/sleep) suspends the box when idle, wakes it on a timer and before scheduled jobs, and loads
the model only on demand. [esp-wake](components/esp-wake) adds an ESP32 registered as a linked Signal device
that sends Wake-on-LAN the moment a message arrives.

**Can a local vision model catalogue my bookshelf?**
Yes, but not through a book detector: on dense shelves box detectors (YOLO, YOLOE) merge or halve thin spines.
[BookHawk](https://github.com/michaelzm/bookhawk) lets Qwen4 read full-resolution pieces of each shelf row and matches the visible letters
against library catalogues (DNB, Open Library), so nothing is invented; unclear spines are asked back as a picture in the chat.

**Can I use this with Telegram, Discord or a cloud model?**
Most components are independent of the chat app and the model (memory, approvals' host-side pattern, archive,
Home Assistant, sleep). Signal-specific parts are marked. Any OpenAI-compatible model endpoint works.

**Does it work with Claude Code / Codex / other coding agents?**
That's the intended way to use it. `AGENTS.md` (also linked as `CLAUDE.md`) is the entry point; every component
README has the same sections (Why, Depends on, Files, Install, Configuration, Verify, Rollback, Gotchas), so an
agent can install, check and undo each step.

## Repository layout

```
AGENTS.md            entry point for AI agents (CLAUDE.md links here)
llms.txt             short machine-readable index of the repo
docs/                architecture & ports, reference machine, restore procedure, placeholders, README template
components/<name>/   one folder per improvement: README.md + the files to install
scripts/             privacy-scan.sh (run before every commit)
```

## Status and contributing

A personal setup shared as-is: everything here runs daily on the reference machine, single user, German UI
texts (easy to translate: they live in a few prompt and notice strings). Things marked *planned* in a README
are not built yet.

Issues and pull requests are welcome: measurements on other GPUs, other chat platforms, translations, fixes.
Please follow the component template ([docs/component-template.md](docs/component-template.md)), keep personal
data out (placeholders, `*.env.example`) and run `sh scripts/privacy-scan.sh` before committing.

## License

[MIT](LICENSE). Files taken from other projects keep their own terms:
`components/inference-ninfer/chat_template.jinja` is the model's own chat template (one default changed), and
`components/esp-wake/fw/main/signal-ca.pem` is Signal's public root certificate from
[signalapp/libsignal](https://github.com/signalapp/libsignal). Hermes Agent, Qwen4, Hindsight, Paperless-ngx,
Home Assistant and the other tools are installed from their own sources under their own licenses.

If this saved you time, a ⭐ helps other Hermes users find it.

<sub>Keywords: Hermes Agent, NousResearch hermes-agent, self-hosted AI assistant, local LLM agent, Qwen4,
RTX 3090, llama.cpp / GGUF, web search for local LLMs, web grounding, reranking, SearXNG, Web IQ alternative, long-term memory, Hindsight, Signal bot, signal-cli, Home Assistant AI agent,
Paperless-ngx AI, human-in-the-loop approvals, Wake-on-LAN, ESP32, AI server power saving, AGENTS.md.</sub>
