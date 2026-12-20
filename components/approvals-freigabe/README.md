# Approvals (Freigabe)

> One host-side service through which the agent asks the owner for elevated actions (place a shop order, send an
> email); only the owner's 👍 on a Signal card unlocks them, and the service itself carries them out.

## Why
The agent runs with tools, tokens and a terminal inside its container, so any "are you sure?" check that lives in
the same process (Hermes' built-in `/approve` gate, a `pre_tool_call` hook, a SOUL rule) can in principle be
talked around or bypassed by the agent. Real boundaries must sit **outside** the agent:

- The approval is read **directly from the signal-cli event stream** on the host. Signal authenticates the
  sender; only `OWNER_SIGNAL` counts. The agent never sees the card's reactions or quoted replies (its plugin
  even drops quoted replies to `🔐 Freigabe` cards before the model sees them), so it cannot approve itself.
- **Effects run in this service** with credentials the agent does not have:
  - `browser_unlock`: rewrites the shared browser's Chromium *managed policy* (`~/browser/policies/hermes-guard.json`,
    mounted read-only into the browser) without the capability's URL patterns for `window_minutes`. Chromium
    re-reads managed policy live (~10 s, tested). Payment providers (PayPal/Klarna) stay blocked even then.
  - `mail_send`: calls the mail service's `/internal/decide` with `MAIL_INTERNAL_TOKEN`, a token that exists only
    on the host. The agent can create drafts but can never send one.
- Fail-safe: on every start, anything still "approved" becomes "timeout" (locked). A janitor re-applies the
  locked policy every 15 s, so a manual or accidental edit is reverted. Requests expire (`request_ttl_minutes`).

This replaced two earlier one-off gates (a shop gate and the mail service's own Signal buttons) with one general
mechanism: a new elevated action = one entry in `capabilities.json` (+ an effect type in `freigabe.py` if new).

## Depends on
- `components/signal` (signal-cli JSON-RPC daemon on `172.17.0.1:8096`, the assistant's own number).
- `components/browser` for `browser_unlock` (shares `~/browser/policies`).
- `components/mail` for `mail_send`.
- Docker, ~30 MB RAM (limit 128 MB).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/freigabe/Dockerfile`, `freigabe.py` | `~/freigabe/` | stdlib Python, port 8098 |
| `host/freigabe/compose.yaml` | `~/freigabe/compose.yaml` | binds 127.0.0.1 + 172.17.0.1 only |
| `host/freigabe/capabilities.example.json` | `~/freigabe/capabilities.json` | what can be requested, by whom, effect |
| `host/freigabe/browser-policy-locked.json` | `~/freigabe/` | the *locked* browser policy (must match `components/browser`) |
| `host/freigabe/.env.example` | `~/freigabe/.env` | 3 tokens, chmod 600 |
| `hermes/plugins/freigabe/` | `~/.hermes/plugins/freigabe/` | tools `permission_*` (toolset `freigabe`) + quoted-reply filter |
| `hermes/env.example` | append to `~/.hermes/.env` | `FREIGABE_URL`, `FREIGABE_TOKEN` |
| `hermes/soul.md` | merge into `~/.hermes/SOUL.md` | how the agent must use it |

## Install
1. Copy the files (from the repo root):
   ```bash
   mkdir -p ~/freigabe/data ~/browser/policies
   cp components/approvals-freigabe/host/freigabe/{Dockerfile,freigabe.py,compose.yaml,browser-policy-locked.json} ~/freigabe/
   cp components/approvals-freigabe/host/freigabe/capabilities.example.json ~/freigabe/capabilities.json
   cp components/approvals-freigabe/host/freigabe/.env.example ~/freigabe/.env && chmod 600 ~/freigabe/.env
   cp -r components/approvals-freigabe/hermes/plugins/freigabe ~/.hermes/plugins/
   ```
2. Replace `<OWNER_SIGNAL_NUMBER>` (compose), `<BOT_MAILBOX>` (capabilities), `<OWNER_NAME>`/`<ASSISTANT_NAME>`
   (plugin, freigabe.py) — see `docs/placeholders.md`.
3. Fill `~/freigabe/.env` (generate tokens with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`) and add
   `FREIGABE_URL` + `FREIGABE_TOKEN` (= `IRIS_TOKEN`) to `~/.hermes/.env`. The mail service needs `FREIGABE_TOKEN`
   (= `MAIL_CALLER_TOKEN`) and `MAIL_INTERNAL_TOKEN` in `~/mail/.env` (see `components/mail`).
4. `cd ~/freigabe && docker compose up -d --build`
5. Enable the plugin and toolset in Hermes, then restart Hermes:
   ```yaml
   # ~/.hermes/config.yaml
   plugins:
     enabled: [..., freigabe]
   platform_toolsets:
     signal: [hermes-signal, ..., freigabe]
   ```
   then `cd ~/hermes && docker compose restart`.
6. Merge `hermes/soul.md` into `~/.hermes/SOUL.md` (the agent keeps the old SOUL until `/new`).

## Configuration
- `capabilities.json` entry fields: `title` and `explain` (shown on the card, German), `callers` (caller names from
  the token map in `freigabe.py`: `iris` = the Hermes agent, `mail` = the mail service), `effect`
  (`{"type": "browser_unlock", "patterns": [regex...]}` or `{"type": "mail_send"}`), `window_minutes` (how long a
  browser unlock lasts), `request_ttl_minutes` (unanswered card expires), `one_at_a_time`.
- Add a capability: edit `~/freigabe/capabilities.json`, then `docker compose up -d --build` (the file is baked
  into the image, so the agent cannot read or change it). A new *kind* of effect needs code in `decide()`.
- Owner input on a card: 👍/✅ = yes, 👎/❌ = no (skin tones accepted), or a quoted reply `ja`/`ok`/`senden`/
  `bestellen` vs `nein`/`ablehnen`/`verwerfen`/`abbrechen`.
- Secrets (names only): `IRIS_TOKEN`, `MAIL_CALLER_TOKEN`, `MAIL_INTERNAL_TOKEN` in `~/freigabe/.env`;
  `FREIGABE_TOKEN` in `~/.hermes/.env` and `~/mail/.env`.

## Verify
```bash
docker logs freigabe | tail -3          # "freigabe on :8098 - capabilities: rewe_bestellen, mail_senden"
cat ~/browser/policies/hermes-guard.json  # identical to browser-policy-locked.json while nothing is approved
set -a; . ~/freigabe/.env; set +a
curl -s -H "Authorization: Bearer $IRIS_TOKEN" http://127.0.0.1:8098/capabilities   # lists rewe_bestellen only
curl -s http://127.0.0.1:8098/capabilities                                          # {"error": "unauthorized"}
unset IRIS_TOKEN MAIL_CALLER_TOKEN MAIL_INTERNAL_TOKEN
```
End to end: ask the agent in Signal to order the basket. A `🔐 Freigabe (#id): …` card arrives; 👍 → the card is
edited to "🔓 Erlaubt … 20 Min", the policy file loses its rewe.de entries; `permission_done`/cancel/timeout puts
them back ("wieder gesperrt").

## Rollback
`cd ~/freigabe && docker compose down`, remove `freigabe` from `plugins.enabled` and `platform_toolsets`, restart
Hermes. The browser policy stays in its last written state: copy `browser-policy-locked.json` to
`~/browser/policies/hermes-guard.json` to be sure it is locked. Mail drafts can then no longer be sent.

## Gotchas
- Hermes' built-in approval gate looked tempting but is in-process: the agent holds the tokens and a terminal, so
  it is not a boundary. Keep every real permission check host-side.
- The `browser_unlock` patterns are regexes matched against the *blocklist entries*, not against URLs. Keep the
  locked policy and the browser's mounted policy file in sync (`components/browser`).
- The REWE checkout paths in the policy were guesses until verified with a logged-in basket. The basket page
  `rewe.de/shop/checkout/basket` is always allowed (URLAllowlist), so the agent can read and fix the basket.
- Long details (> 1800 chars) are sent as plain messages first and the card (the message to react to) last.
- Approving with a reaction needs a long-press on the card in Signal; the card text says so.
- The caller name `iris` and env `IRIS_TOKEN` are a historic persona name; renaming means changing both
  `freigabe.py` (CALLERS) and `capabilities.json`.
