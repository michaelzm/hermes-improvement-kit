# AGENTS.md: start here

You are an AI agent and someone handed you this repository. It is a kit of tested improvements for a
**self-hosted Hermes Agent** (NousResearch) that runs fully local: one Linux box with a 24 GB GPU, the
owner talks to the agent over Signal. Every component is a small, documented, reversible change.

Read this file, then only the component READMEs you need. Each component README has the same sections
(see `docs/component-template.md`): Why, Depends on, Files, Install, Configuration, Verify, Rollback, Gotchas.

## What do you need to do?

| Task | Read |
|---|---|
| Restore the original machine after a failure | `docs/restore.md`, then `components/backup` |
| Improve an existing Hermes setup | the table below; pick components, respect "Depends on" |
| Build the whole setup from scratch | `docs/architecture.md`, then the install order below |
| Understand why something is the way it is | the component's "Why" and "Gotchas" sections |

## Components

| Folder | What it gives you | Needs |
|---|---|---|
| `components/host` | Headless host, SearXNG web search, host fixes (DNS, linger, suspend) | Ubuntu + Docker |
| `components/inference-ninfer` | Qwen4-35B-A3B on one RTX 3090: 262k context, MTP + vision together, chat-template fix, RAM-locked draft table, watchdog, rollback to HyperQwen | NVIDIA GPU 24 GB |
| `components/embeddings` | Multilingual CPU embeddings (harrier-oss-v1-0.6b) for memory and archive search | — |
| `components/signal` | signal-cli daemon + voice proxy (iOS-playable voice notes, German notices) | a phone number for the bot |
| `components/hermes-core` | Hermes compose + the config changes that matter (reasoning, quiet chat, local STT/TTS, session reset), behaviour rules template | inference, signal |
| `components/memory-hindsight` | Long-term memory with Hindsight, local-only; Qwen4 query rewrite + Qwen4 pick instead of the slow CPU reranker (0.7–1.3 s instead of 6–9 s) | inference, embeddings, hermes-core |
| `components/web-evidence` | Web search that returns the sections answering the question (SearXNG + Exa + Parallel, local cross-encoder ranking on the CPU, reads pages when needed, warns when nothing fits); page reader; note on where facts come from | host, hermes-core |
| `components/tts` | Local German TTS (KittenTTS 2) behind an OpenAI-compatible API | hermes-core |
| `components/approvals-freigabe` | Host-side approvals: owner reacts 👍/👎 on a Signal card; the agent can never approve itself | signal |
| `components/mail` | Agent mailbox: read, search, attachments, drafts; sending only after approval; email-drafting skill | approvals-freigabe |
| `components/browser` | Shared Chromium the agent drives via CDP and the owner can take over; checkout locked by policy; login vault commands | approvals-freigabe |
| `components/archive-paperless` | Paperless-ngx archive; `/archivan … /archivaus` photo intake over Signal with automatic stack splitting; PaddleOCR + Qwen4 validator; read-only archive tools | inference, embeddings, signal |
| `components/home-assistant` | Home Assistant + Matter/Thread; heating schedule as helpers; agent admin plugin and handbook skill; watchdogs | hermes-core |
| `components/backup` | Encrypted restic backup to iCloud Drive via rclone; restore procedure; backup watchdog | — |
| `components/claude-relay` | Optional: talk to Claude Code on the box from Signal (`/claudean`, `/claudeaus`) | signal |
| `components/sleep` | Suspend when idle, timer wakes (5 min day / 30 min night + cron jobs + HA time triggers), model loaded on demand through a gate on :8000; agent tool `wachplan` | inference-ninfer, signal, hermes-core |
| `components/esp-wake` | Optional: ESP32 as a linked Signal device that wakes the sleeping box by Wake-on-LAN within seconds of a message; OLED status | sleep, an ESP32 |
| `components/bookhawk` | Optional: home library from shelf photos (own repository michaelzm/bookhawk, plugin `bookhawk`: tool `books`, command `/books`), LAN web UI, HTML export | inference, signal, hermes-core |

## Install order (fresh machine)

1. `host` → 2. `inference-ninfer` → 3. `embeddings` → 4. `signal` → 5. `hermes-core` →
6. `memory-hindsight` → 7. `web-evidence`, `tts` → 8. `approvals-freigabe` → 9. `mail`, `browser` →
10. `archive-paperless` → 11. `home-assistant` → 12. `backup` → 13. `claude-relay` (optional) →
14. `sleep` (optional, last: it moves the model behind its gate; needs `sudo` once) → 15. `esp-wake` (optional) →
16. `bookhawk` (optional).

Install folders differ from component names, because scripts and units refer to them. Each component
README's "Files" table gives the exact target. Usual targets: `inference-ninfer` → `~/ninfer-all`,
`embeddings` → `~/embeddings`, `memory-hindsight` → `~/hindsight`, `hermes-core` → `~/hermes`,
`approvals-freigabe` → `~/freigabe`, `archive-paperless` → `~/paperless` + `~/archivki`,
`home-assistant` → `~/homeassistant`, `host` → `~/desktop` + `~/searxng`; others `~/<name>`.
Hermes plugins, skills and scripts go into `~/.hermes/` (mounted as `/opt/data` in the Hermes container).
In component folders, `host/<dir>` installs to `~/<dir>` and `hermes/...` to `~/.hermes/...`.

## Conventions

- **Placeholders**: personal values are `<UPPER_SNAKE>` (list: `docs/placeholders.md`). Replace them
  before installing: `grep -rnoE '<[A-Z][A-Z0-9_]+>' components/<name>`.
- **Secrets**: never in the repo. Each component has `*.env.example` with the variable names. Create
  the real `.env` next to the compose file, `chmod 600`. Shared tokens must match on both sides (the
  README says which).
- **Paths**: `$HOME` / `${HOME}`; Hermes data is `~/.hermes` on the host, `/opt/data` in the container.
- **Ports**: services bind `127.0.0.1` and `172.17.0.1` (the Docker bridge gateway); Hermes reaches them as
  `host.docker.internal:<port>`. Port table: `docs/architecture.md`.
- **Language**: user-facing texts (Signal notices, approval cards, skills) are German.
- **Model**: everything that calls an LLM uses the local OpenAI-compatible endpoint
  `http://host.docker.internal:8000/v1`, model id `qwen4`, usually with
  `chat_template_kwargs: {"enable_thinking": false}` for small helper calls.

## Rules for agents working with this kit

- **Ask the owner** before anything outward-facing or hard to undo: sending mail, ordering, deleting data,
  exposing a port to the LAN, pushing to a public repository.
- **Secrets are typed by the owner**, never pasted into chat or logs: Apple ID / iCloud login, restic
  password, Signal registration codes, passwords for the vault. Never print a `.env` file.
- **Approvals stay host-side.** Do not move an approval check into a Hermes plugin; the agent has a
  terminal and tokens inside its container.
- **No bot-check bypass** (no CAPTCHA solvers, no stealth plugins). The owner solves checks in the viewer.
- **Hindsight**: after a test with `hermes -z`, delete the test's document
  (`DELETE /v1/default/banks/<bank>/documents/<id>`). Never call `DELETE …/banks/<bank>/memories`: it
  wipes the whole bank.
- **GPU**: only one inference server at a time. Do not restart Qwen4 while a desktop session holds VRAM.
- **Before committing to this repo**: `sh scripts/privacy-scan.sh` must print `privacy scan: clean`.

## Verify the whole setup

```bash
docker ps --format '{{.Names}}\t{{.Status}}' | sort          # all containers Up
curl -s localhost:8000/v1/models                               # qwen4, context 262144
curl -s localhost:8091/health                                  # embeddings ok
curl -s -o /dev/null -w '%{http_code}\n' localhost:8893/health # 200 (Hindsight)
docker exec -u hermes hermes hermes memory status              # hindsight available
grep qwen_pick ~/.hermes/logs/agent.log | tail -2              # "installed" + "picked, N of 50"
```

Then send the bot a Signal message and a voice note; expect a German text answer and a playable voice reply.
Each component's README has its own Verify section with more checks.
