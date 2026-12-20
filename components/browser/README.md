# Shared browser (+ vault logins, REWE shopping skill)

> A real, persistent Chromium that Hermes drives over CDP and the owner can watch and use through a web viewer, with
> a browser-enforced block on checkout/payment pages, chat commands to save logins, and a shopping skill.

## Why
- Hermes' built-in headless Chromium got Cloudflare's "Just a moment…" page on rewe.de; this real (non-headless)
  Chromium loaded it without a check (Dec 2026). When a human check or login does appear, the agent stops and asks
  the owner to do it in the shared viewer. **No bot-check bypass** (no CAPTCHA solvers, stealth plugins, fake
  fingerprints, proxies) — that is a SOUL rule and a design decision.
- Trust boundary: the agent may search and fill the basket. Checkout and payment pages are blocked by a Chromium
  *managed policy* mounted read-only (the agent cannot change it over CDP). Ordering is only possible after the
  owner's 👍 (`components/approvals-freigabe` lifts the checkout block for 20 min). Payment providers stay blocked
  always, and the agent never enters or changes payment data, addresses or account settings.
- Logins: `/vault_add <site> <login> <password>` in the Signal chat is handled by a plugin **before** any agent turn,
  so the password is never part of the conversation, the session archive or long-term memory. It goes into Hermes'
  local encrypted vault and `browser_vault` fills it only on exactly that origin. Hermes' own save-login prompt only
  works in the CLI/desktop app, hence this plugin.
- The plugin also prefixes a plain `/help` (or `/hilfe`) with a "Passwörter (Vault)" section, because Hermes' own help
  never lists plugin commands.

## Depends on
- Docker, ~1–2 GB RAM while browsing (limit 2 GB), `shm_size 1g`.
- Hermes with `browser.cdp_url` pointing at the CDP sidecar.
- `components/approvals-freigabe` for ordering (shares `~/browser/policies`).
- `components/signal` for the chat commands.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/browser/compose.yaml` | `~/browser/compose.yaml` | chromium + `cdp` socat sidecar |
| `host/browser/.env.example` | `~/browser/.env` | viewer login (chmod 600) |
| `host/browser/init/10-clear-profile-lock.sh` | `~/browser/init/` | removes stale profile locks at start |
| `host/browser/policies/hermes-guard.json` | `~/browser/policies/hermes-guard.json` | locked policy; Freigabe rewrites it |
| `host/browser/config/.config/labwc/autostart` | `~/browser/config/.config/labwc/autostart` | restart Chromium when it exits (create after the first start, keep the original as `autostart.orig`) |
| `hermes/plugins/vault_chat/` | `~/.hermes/plugins/vault_chat/` | `/vault_add`, `/vault_list`, `/vault_remove`, `/help` hook |
| `hermes/skills/rewe-browser-shopping/SKILL.md` | `~/.hermes/skills/rewe-browser-shopping/SKILL.md` | **template**: fill in market, budget, preferences |
| `hermes/soul.md` | merge into `~/.hermes/SOUL.md` | browser rules |

## Install
1. Copy (from the repo root):
   ```bash
   mkdir -p ~/browser && cp -r components/browser/host/browser/{compose.yaml,init,policies} ~/browser/
   cp components/browser/host/browser/.env.example ~/browser/.env && chmod 600 ~/browser/.env   # then fill it
   cp -r components/browser/hermes/plugins/vault_chat ~/.hermes/plugins/
   cp -r components/browser/hermes/skills/rewe-browser-shopping ~/.hermes/skills/
   ```
2. Fill the placeholders in the skill (`<OWNER_NAME>`, `<POSTCODE>`, `<PICKUP_MARKET>`, `<GROCERY_BUDGET>`, `<HOST>`)
   and in `vault_chat` (`<ASSISTANT_NAME>`).
3. `cd ~/browser && docker compose up -d`; wait ~30 s, then install the Chromium restart loop:
   ```bash
   cp ~/browser/config/.config/labwc/autostart ~/browser/config/.config/labwc/autostart.orig
   cp components/browser/host/browser/config/.config/labwc/autostart ~/browser/config/.config/labwc/autostart
   cd ~/browser && docker compose restart
   ```
4. Hermes `~/.hermes/config.yaml`: `browser.cdp_url: http://172.17.0.1:9223`; add `vault_chat` to `plugins.enabled`.
   Merge `hermes/soul.md`. Restart Hermes.
5. From your laptop: `ssh -L 3001:localhost:3001 <HOST>`, open https://localhost:3001 (self-signed certificate
   warning is expected), log in to the shop once.

## Configuration
- Blocked/allowed URLs: `policies/hermes-guard.json` (`URLBlocklist`, `URLAllowlist`). The copy in
  `~/freigabe/browser-policy-locked.json` must be identical — Freigabe writes the locked version back every 15 s.
- Start page and language: `CHROME_CLI` in compose.
- Secrets (names only): `BROWSER_USER`, `BROWSER_PASSWORD` in `~/browser/.env`. Site logins live in Hermes' vault
  (`~/.hermes/vault`, key next to it), added only via `/vault_add`.

## Verify
```bash
curl -s http://172.17.0.1:9223/json/version | head -3     # Chromium answers on CDP (from the host)
docker exec -u hermes hermes curl -s http://172.17.0.1:9223/json/version | head -2   # and from the Hermes container
```
- In Signal: `/vault_list` → "Der Vault ist leer…" or a list without passwords; `/help` starts with "🔑 Passwörter (Vault)".
- Ask the agent to open rewe.de and search a product; watch it in the viewer.
- With nothing approved, navigating to `rewe.de/shop/checkout` (after the basket page) is blocked by policy.

## Rollback
`cd ~/browser && docker compose down` (the profile stays in `~/browser/config`). Remove `browser.cdp_url` to fall
back to Hermes' built-in headless browser; remove `vault_chat` from `plugins.enabled`.

## Gotchas
- Chromium only binds CDP to its own localhost → the `cdp` sidecar (socat in chromium's network namespace) forwards
  it. Use `172.17.0.1`, not `host.docker.internal`: Chrome rejects non-IP `Host` headers on CDP.
- A recreated container finds a stale `SingletonLock` ("profile in use by another computer") and never opens CDP.
  Fixed by the fixed `hostname` plus `init/10-clear-profile-lock.sh`.
- Chromium quits when the last tab closes (the agent tidies tabs) → the labwc autostart loop restarts it. The `cdp`
  sidecar must restart with chromium (`depends_on … restart: true`); after a plain `docker restart browser` also run
  `docker compose restart cdp`.
- Chromium reloads managed policy live (~10 s) — no restart needed when Freigabe unlocks/locks.
- Signal cannot delete the user's message, so after `/vault_add` the plugin asks the user to delete it themselves.
  (On Telegram the plugin deletes it via the bot API.) The message still passed the messenger's servers.
- The viewer is bound to 127.0.0.1 on purpose (headless/remote owner). CDP = full control of all sessions: never
  publish 9223 to the LAN.
- REWE login is on `https://account.rewe.de` (exact-origin fill) and has a Cloudflare Turnstile: the owner logs in
  once in the viewer; the session then persists in the profile.
- The REWE skill's selectors (shadow-DOM market picker, add-to-basket test IDs, the "quantity setter doubles" pitfall)
  were found by the agent; let it keep the skill updated.
