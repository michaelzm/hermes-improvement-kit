# bookhawk

> Photograph your bookshelves and talk to your library: the local vision model reads the spines, library catalogues confirm the
> books, unclear ones come back as a picture you answer in plain words. Lives in its own repository:
> **[michaelzm/bookhawk](https://github.com/michaelzm/bookhawk)**.

## Why
"Do I own anything by X?", "what haven't I read yet?", "who has my copy of Y?" need an inventory, and nobody types one. BookHawk makes it
from photos and hands it to Hermes: tool `books`, command `/books`, a skill, and the whole library as one HTML file for the phone.

## Depends on
- `inference-ninfer`: any OpenAI-compatible server with a vision model works; Qwen4 is what it was built with.
- `hermes-core`, `signal`: chat commands, photo sessions, quoted replies. Without them it still has web pages and an HTTP API.
- Optional: `embeddings` (search by meaning), SearXNG from `host` (web search for spines no catalogue explains), `sleep` (keep-awake).
- About 60 MB RAM idle, no GPU of its own.

## Files
None here. Everything is in the BookHawk repository, including the Hermes plugin (`hermes-plugin/`) and an `AGENTS.md`.

## Install
```bash
git clone https://github.com/michaelzm/bookhawk.git ~/bookhawk && cd ~/bookhawk
cp .env.example .env && chmod 600 .env && mkdir -m 700 data
```
In `.env`:
```bash
BOOKHAWK_MODEL_URL=http://host.docker.internal:8000/v1
BOOKHAWK_MODEL=qwen4
BOOKHAWK_EMBED_URL=http://host.docker.internal:8091/v1        # components/embeddings
BOOKHAWK_SEARXNG_URL=http://host.docker.internal:8888         # components/host
BOOKHAWK_SIGNAL_URL=http://host.docker.internal:8096          # components/signal
BOOKHAWK_SIGNAL_OWNER=<OWNER_SIGNAL_NUMBER>
BOOKHAWK_UI_URL=http://<HOST>:8100
```
`compose.override.yaml` next to it (ignored by git) for what is special in this kit:
```yaml
services:
  bookhawk:
    volumes:
      - ../sleep/holds:/holds            # keep-awake requests for components/sleep (mkdir -m 700 ~/sleep/holds)
    ports:
      - "172.17.0.1:8101:8101"           # Hermes runs in Docker
```
Then `docker compose up -d --build`, and the plugin:
```bash
docker exec -u hermes hermes hermes plugins install michaelzm/bookhawk/hermes-plugin --enable
```
Set `api_url: http://host.docker.internal:8101` in the plugin's settings, add the toolset `bookhawk` to the platforms that should have it, restart Hermes.
Ask the owner before publishing `:8100` on the LAN: the pages have no login.

## Verify
`curl -s localhost:8101/api/state` returns JSON. In the chat `/books` answers without the model. `python3 tools/demo_shelf.py shelf.jpg` draws a test shelf.

## Rollback
`cd ~/bookhawk && docker compose down` (data stays in `data/`), `hermes plugins disable bookhawk`.

## Gotchas
- With `sleep`: BookHawk writes `~/sleep/holds/bookhawk.json` while it works, so the box does not suspend in the middle of a shelf.
- The Signal proxy passes BookHawk's commands, session photos and quoted replies on at once instead of holding them until the model is loaded.
- One or two shelf boards per photo, straight from the front, no zoom. Signal's "HD" photo quality makes a visible difference.
