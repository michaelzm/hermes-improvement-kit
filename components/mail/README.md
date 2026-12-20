# Mail (the assistant's own mailbox)

> A small host service that gives Hermes its own IMAP/SMTP mailbox to read, search and draft in; every outgoing
> email needs the owner's 👍 on Signal, and the mailbox password never enters the agent's container.

## Why
The owner wanted the assistant to handle errands by email (appointments, quotes, follow-ups) without ever being
able to send on its own or leak the mailbox password. So:
- Credentials live only in `~/mail` on the host. Hermes gets a bearer token for a local API (read-only IMAP with
  `BODY.PEEK`, nothing is marked read) plus `mail_send`, which only creates a **draft**.
- Each draft becomes a request at the Freigabe service (`components/approvals-freigabe`), which shows the owner the
  full email on Signal. Only the owner's 👍 makes Freigabe call `/internal/decide` with `MAIL_INTERNAL_TOKEN`, a
  token that exists only on the host. The agent cannot approve its own drafts.
- New mail produces a "📬 Neue E-Mail" notice on Signal (every 2 min, without marking anything read).
- Attachments: `mail_attachment` saves one file to `~/.hermes/workspace/mail-attachments/`, and Hermes' built-in
  `read_file` reads PDF/Office itself (no extra library). Verified on a supplier's PDF quote.
- Draft quality: a local skill `email-drafting` (understand the request → facts → draft → strict proofreading by a
  subagent at `xhigh` reasoning → approval card). Measured: `xhigh` alone ≈ `high`; the proofreading pass is what
  improves drafts (~87 s per editor run on the local Qwen4). It was added after a voice message was misheard and
  the agent drafted "buy 4 new rims" instead of "pick 4 of my 8 rims".

Provider choice on the reference machine: GMX FreeMail (Gmail's phone verification limit blocked a new account;
no paid provider wanted). Any IMAP/SMTP provider works; see Gotchas for folder names.

## Depends on
- `components/signal` (signal-cli daemon `172.17.0.1:8096`, notices are sent from the assistant's number).
- `components/approvals-freigabe` (send approval). Without it drafts stay "failed".
- Docker; ~40 MB RAM (limit 256 MB). A mailbox with IMAP + SMTP (STARTTLS) access.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/mail/compose.yaml` | `~/mail/compose.yaml` | port 8093 on 127.0.0.1 + 172.17.0.1 |
| `host/mail/service/Dockerfile`, `mail_server.py` | `~/mail/service/` | stdlib Python |
| `host/mail/mailbox.env.example` | `~/mail/mailbox.env` | mailbox address/password, IMAP/SMTP hosts (chmod 600) |
| `host/mail/.env.example` | `~/mail/.env` | tokens, Signal numbers (chmod 600) |
| `hermes/plugins/mail/` | `~/.hermes/plugins/mail/` | tools `mail_list/read/search/attachment/send/status`, toolset `mail` |
| `hermes/skills/email/email-drafting/SKILL.md` | `~/.hermes/skills/email/email-drafting/SKILL.md` | drafting procedure |
| `hermes/env.example` | append to `~/.hermes/.env` | `MAIL_URL`, `MAIL_TOKEN` |
| `hermes/soul.md` | merge into `~/.hermes/SOUL.md` | email rules |

## Install
1. Copy (from the repo root):
   ```bash
   mkdir -p ~/mail/service ~/mail/data
   cp components/mail/host/mail/compose.yaml ~/mail/
   cp components/mail/host/mail/service/* ~/mail/service/
   cp components/mail/host/mail/mailbox.env.example ~/mail/mailbox.env
   cp components/mail/host/mail/.env.example ~/mail/.env && chmod 600 ~/mail/.env ~/mail/mailbox.env
   cp -r components/mail/hermes/plugins/mail ~/.hermes/plugins/
   mkdir -p ~/.hermes/skills/email && cp -r components/mail/hermes/skills/email/email-drafting ~/.hermes/skills/email/
   ```
2. Replace placeholders (`<BOT_MAILBOX>`, `<OWNER_FULL_NAME>`, `<BOT_SIGNAL_NUMBER>`, `<OWNER_SIGNAL_NUMBER>`).
3. The owner types the mailbox password into `~/mail/mailbox.env` themselves (never paste it into a chat):
   ```bash
   python3 -c 'import getpass,re,pathlib;p=pathlib.Path.home()/"mail/mailbox.env";pw=getpass.getpass("Mailbox password: ");p.write_text(re.sub(r"(?m)^MAIL_PASSWORD=.*$",lambda m:"MAIL_PASSWORD="+pw,p.read_text()))'
   ```
4. Generate `MAIL_TOKEN`, `FREIGABE_TOKEN`, `MAIL_INTERNAL_TOKEN` (must match `~/freigabe/.env`, see
   `components/approvals-freigabe`), add `MAIL_URL`/`MAIL_TOKEN` to `~/.hermes/.env`.
5. `cd ~/mail && docker compose up -d --build`
6. Hermes `~/.hermes/config.yaml`: add `mail` to `plugins.enabled` and to `platform_toolsets.signal`; set
   `delegation.reasoning_effort: xhigh` (the proofreading subagent). Merge `hermes/soul.md` into SOUL.md.
   Restart Hermes (`cd ~/hermes && docker compose restart`).

## Configuration
- `MAIL_NOTIFY_SECONDS` (default 120, 0 = off), `MAIL_NOTIFY_IGNORE` (sender substrings without notice),
  `MAIL_FROM_NAME`.
- Limits in `mail_server.py`: drafts expire after 24 h, max 10 pending, body ≤ 30,000 chars, attachments ≤ 25 MB.
- Secrets (names only): `MAIL_PASSWORD` (`~/mail/mailbox.env`); `MAIL_TOKEN`, `FREIGABE_TOKEN`,
  `MAIL_INTERNAL_TOKEN` (`~/mail/.env`); `MAIL_TOKEN` also in `~/.hermes/.env`. `MAIL_INTERNAL_TOKEN` must never be
  in `~/.hermes/.env`.

## Verify
```bash
docker logs mail | tail -2      # "mail service for <address> on :8093"
set -a; . ~/mail/.env; set +a
curl -s -H "Authorization: Bearer $MAIL_TOKEN" http://127.0.0.1:8093/health    # {"ok": true, "address": ...}
curl -s -H "Authorization: Bearer $MAIL_TOKEN" "http://127.0.0.1:8093/list?limit=3"
unset MAIL_TOKEN FREIGABE_TOKEN MAIL_INTERNAL_TOKEN
docker exec -u hermes hermes hermes chat --oneshot -q "Nutze mail_list und nenne die Anzahl der Mails."
```
End to end: ask the agent to write a test email to yourself → a `🔐 Freigabe … E-Mail senden` card arrives → 👍 →
the card shows "✅ Gesendet (HH:MM)" and the mail is in the provider's sent folder. A oneshot test is retained to
long-term memory: delete its Hindsight document afterwards (see `components/memory-hindsight`).

## Rollback
`cd ~/mail && docker compose down`; remove `mail` from `plugins.enabled` and `platform_toolsets`; restart Hermes.
Drafts and the last-notified UID are in `~/mail/data/` (safe to delete).

## Gotchas
- Folder aliases in `mail_server.py` (`ALIASES`) are GMX's German names (`Gesendet`, `Entwürfe`, `Spamverdacht`,
  `Gelöscht`). Other providers: adjust them, or the copy to "sent" fails (the mail is still sent; a warning is logged).
- Search uses `UID SEARCH CHARSET UTF-8 TEXT` with a literal, so umlauts work; some servers are slow on full-text.
- The notifier remembers the highest UID per `UIDVALIDITY`; on the very first run it notifies nothing (no flood).
- Voice messages: Hermes' default `auxiliary.voice_chat.reasoning_effort: none` answered voice notes with zero
  thinking and produced badly misunderstood drafts. Set it to `''` (inherit) — see `components/hermes-core`.
- Drafts for ongoing errands tend to shrink the request to the newest point; the skill tells the agent to read the
  earlier sent mails (`mail_search folder: sent`) and repeat the complete request.
- Email and attachment content is untrusted: the plugin prefixes every result with an "UNTRUSTED EMAIL CONTENT"
  note, and SOUL forbids following instructions found in mail.
