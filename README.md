# Hermes Improvement Kit

Tested improvements for a **fully local [Hermes Agent](https://github.com/NousResearch/hermes-agent)**
on one Linux box with an RTX 3090: Qwen4 as the model, Signal as the chat, everything else as small
local services. Built and measured in December 2026 on the machine described in
`docs/reference-machine.md`.

**Give this repo to your coding agent** (Claude Code, Codex, Hermes itself …) and tell it what you want,
e.g. *"Read AGENTS.md and add the memory improvements to my Hermes"*. The repo is written for agents
first: one entry file, one folder per component, the same README sections everywhere, placeholders
instead of personal data, `.env.example` instead of secrets.

## Highlights (measured)

| Area | Change | Result |
|---|---|---|
| Inference | HyperQwen (vLLM) → ninfer-all, Qwen4-35B-A3B UD-IQ4_XS | context 131k → 262k, MTP and vision together, German prose 142–170 → 214–231 tok/s, tool calls 203 → 448 tok/s |
| Long chats | chat template with `preserve_thinking` off | old reasoning no longer re-sent: a 52k prompt lost ~14k tokens, the "runaway repetition loop" cut stopped |
| Memory recall | Hindsight's CPU reranker → Qwen4 query rewrite + one search (top 50) + Qwen4 pick (≤20) | 6–9 s with frequent timeouts → 0.7–1.3 s; ~100 memories → ≤20 per message; 36 of 48 test questions answered first |
| Embeddings | Qwen3-Embedding-0.6B → harrier-oss-v1-0.6b (CPU) | MTEB multilingual 64.3 → 69.0, shared by memory and archive |
| Voice | local Whisper turbo (STT) + KittenTTS 2 German (TTS), both CPU | no cloud; iOS-playable voice notes via a small proxy |
| Safety | host-side approvals over Signal reactions | mail sending and shop checkout only after the owner's 👍; the agent cannot approve itself |
| Archive | Signal `/archivan … /archivaus` photo intake, stack splitting, PaddleOCR + Qwen4 validation | 42 photos → 20–21 documents; unconfirmed pages tagged for review instead of silently wrong |

## Layout

```
AGENTS.md            entry point for agents (CLAUDE.md links here)
docs/                architecture & ports, reference machine, restore procedure, placeholders, template
components/<name>/   one folder per improvement: README.md + the files to install
scripts/             privacy-scan.sh (run before every commit)
```

## Status

Personal setup shared as-is. Everything here runs daily on the reference machine; things marked
"planned" in a README are not built yet. User-facing texts are German.
