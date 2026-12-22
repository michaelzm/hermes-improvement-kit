# claude-relay (optional)

> Talk to Claude Code on the server from Signal: `/claudean` opens a session, messages go to Claude Code and its
> answers come back on Signal, `/claudestopp` aborts a step, `/claudeaus` ends it. The Hermes agent stays out.
> And for the session that already runs in a terminal: `/c <text>` reaches it, `say.sh` answers. Close the laptop, go on by phone.

## Why
The owner runs the box headless and wanted to extend or fix the setup from the phone ("you will be gone one
day"). Claude Code already works in the home folder with its own memory; this relay is a ~300-line stdlib Python
service that bridges Signal to `claude -p --resume`, nothing more.

Trust design:
- The relay reads the owner's messages **directly from signal-cli's event stream**; the sender is authenticated
  by Signal. Messages from any other number — including the Hermes agent's own — are ignored, so the agent
  cannot inject prompts into Claude Code.
- Claude Code runs with `--permission-mode auto --permission-prompts none`: anything that would need an
  interactive OK is refused, not silently allowed. `sudo` is never available (the owner gets a short command).
- A Hermes plugin (`pre_gateway_dispatch` hook) drops the relay commands and, while a session is active, all
  owner DMs on the Hermes side, so the agent does not answer in parallel.

## Depends on
- `signal` (signal-cli on `127.0.0.1:8096`).
- Claude Code installed for the user (`~/.local/bin/claude`) and a long-lived token from `claude setup-token`
  (a Claude subscription).
- systemd user services with lingering enabled (`loginctl enable-linger $USER`) so it runs headless.
- `hermes-core` for the plugin (optional but recommended).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `relay.py` | `~/claude-relay/relay.py` | listener, worker, idle watch, `GET :8099/status` (read-only) |
| `listen.py` | `~/claude-relay/listen.py` | for a session in a terminal: prints each `/c` message, or ends with the first one (`--once`) |
| `say.sh` | `~/claude-relay/say.sh` | `say.sh "text"`: that session writes to the owner |
| `set-token.sh` | `~/claude-relay/set-token.sh` | asks for the token without echo, writes `secrets.env`, restarts the service |
| `claude-relay.service` | `~/.config/systemd/user/claude-relay.service` | runs `relay.py` with both env files |
| `relay.env.example` | `~/claude-relay/relay.env` | owner number, names, limits |
| `secrets.env.example` | `~/claude-relay/secrets.env` (chmod 600) | `CLAUDE_CODE_OAUTH_TOKEN` |
| `hermes-plugin/` | `~/.hermes/plugins/claude_relay/` | keeps the agent quiet during a session |

## Install
1. ```bash
   mkdir -p ~/claude-relay && cp components/claude-relay/{relay.py,listen.py,say.sh,set-token.sh} ~/claude-relay/
   cp components/claude-relay/relay.env.example ~/claude-relay/relay.env        # fill in the placeholders
   cp components/claude-relay/claude-relay.service ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now claude-relay.service
   ```
2. The owner (not the agent, the token is a secret): `claude setup-token`, then `sh ~/claude-relay/set-token.sh`
   and paste the token when asked.
3. Hermes plugin:
   ```bash
   cp -r components/claude-relay/hermes-plugin ~/.hermes/plugins/claude_relay
   docker exec -u hermes hermes hermes plugins enable claude_relay && cd ~/hermes && docker compose restart
   ```
4. Tell the agent about it (SOUL.md section "Claude sessions" in `components/hermes-core/soul-rules.md`).

## Configuration
- `relay.env`: `OWNER_SIGNAL`, `OWNER_NAME`, `ASSISTANT_NAME`, `SIGNAL_URL`, `WORKDIR` (default home),
  `IDLE_HOURS` (3), `RUN_TIMEOUT_MIN` (45), `STATUS_BIND` (`127.0.0.1,172.17.0.1`).
- Secret: `CLAUDE_CODE_OAUTH_TOKEN` in `secrets.env`, written only by `set-token.sh`.
- Commands (German-friendly variants accepted): `/claudean`, `/claudeaus`, `/claudestopp`; messages queued while
  Claude works get a ⏳ reaction; answers are split into 1,800-character Signal messages; photos/files are saved
  to `~/claude-relay/inbox` and passed to Claude as paths.

## A session you already have open
1. Put the running Claude Code session into the background with `/bg`: it goes on after the SSH connection is gone (`claude agents` shows it).
2. Tell it: *"Talk to me over Signal: `~/claude-relay/say.sh` sends, `python3 -u ~/claude-relay/listen.py --once` as a background command waits
   for my next message; start it again after each one."*
3. Write `/c <text>` or quote one of its "🤖 Claude" messages. 👀 means that the session has it. Without a listening session the message is kept
   and read by the next one. The Hermes agent ignores these messages and answers everything else as usual.

## Verify
```bash
systemctl --user status claude-relay.service --no-pager | head -3     # active (running)
curl -s localhost:8099/status                                         # {"active": false, "busy": false, "terminal": false}
```
On Signal: `/claudean` → "🛠️ Claude-Sitzung an…"; a question → a typing indicator, then Claude's answer;
`/claudeaus` → "👋 Claude-Sitzung beendet…". During the session the Hermes agent must not reply.

## Rollback
`systemctl --user disable --now claude-relay.service`, `hermes plugins disable claude_relay`, restart Hermes.

## Gotchas
- **"Claude Code ist nicht angemeldet"**: the host CLI login expires; the relay needs the long-lived token from
  `claude setup-token` (set with `set-token.sh`), not an interactive login.
- **Approval cards are not commands**: quoted replies to "🔐 Freigabe" cards are left to the approval service.
- **Relay down = agent answers normally**: the Hermes plugin treats an unreachable `/status` as "no session".
- **Runs as your user with your home as working dir**: Claude Code can read everything you can. Keep
  `--permission-mode auto` and no interactive prompts; do not run it as root.
