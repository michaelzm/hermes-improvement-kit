# Document archive (Paperless + /archivan + archivki)

> Photograph paper mail into Signal, and it lands split into documents, OCR'd, double-checked by a second reader
> and filed in Paperless-ngx; the agent can then search and quote it read-only.

## Why
The owner wanted a reliable paper archive ("lieber langsam und fehlerfrei" — rather slow and error-free) that the
assistant can answer questions from, without the model ever handling the upload or being able to change documents.

```
Signal: /archivan → photos/PDFs → /archivaus
  └─ archiv plugin (Hermes pre_gateway_dispatch hook: the model never sees these messages)
       ├─ segment.py: Qwen4 vision note per page → page-by-page document boundaries → one PDF per document
       └─ Paperless API as the agent's user (view + add only)
Paperless consumes (Tesseract OCR) → workflow "KI-Prüfung freigeben" shares each new document with user archivki
archivki (own container): PaddleOCR on the full-resolution photo + Qwen4 correction against the photo
  ├─ validator: numbers must agree OCR ↔ Qwen (≥ 90 %), else a 2nd independent Qwen reading must agree (≥ 97 %)
  ├─ filing: title, sender, type, date, tags — each checked against the text before it is used
  └─ tags "KI geprüft" (+ "Bitte prüfen" with a note and the raw OCR appended) or "KI-Fehler" after 3 failures
archiv plugin waits for those tags → one summary message in Signal ("✅ Archiviert: …")
Agent tools (paperless plugin, toolset "archiv"): archiv_suchen, archiv_lesen, archiv_datei — read-only
```

Design decisions and measurements:
- **Tesseract alone** (Paperless) is accurate on realistic phone photos and sorted a photographed invoice in ~25–55 s
  with Paperless' built-in AI (local Qwen4). That was the first version (workflow "KI-Sortierung"); it still made
  sender/date errors on photo OCR, so archivki replaced it as the filer.
- **Qwen4 must never get a full-page image**: on HyperQwen a 1240×1754 page OOM-killed the GPU engine. The server
  caps images at ~1 MP (ninfer `--vision-max-merged 1024`), so archivki cuts each page into overlapping strips
  ≤ 0.95 MP (up to ~3 MP per page) and PaddleOCR reads the full-resolution photo on the CPU.
- **archivki** reads ~0.5–1 min per page, idles at ~20 MB (PaddleOCR loads lazily; the process exits after each
  batch so ~2.5 GB go back to the system and Docker restarts a small poller), peaks at 1.3–2.5 GB while reading.
- **Stack splitting** (segment.py) was tested on 42 photos of a folder → 20–21 documents. Rules, in order: a
  matching page marker (2/5 after 1/5) continues; the same reference number continues (numbers are read more
  reliably than page markers on photos) unless the date differs (day/month swap tolerated) → new letter; a
  same-length *different* number → new document; "1/N" starts a document; otherwise Qwen4 compares last and new page
  side by side (reasoning `low`, majority of up to 3 votes). Blank pages are dropped, an out-of-order "k von N" page
  rejoins its document, duplicates of a page stay in the document, and any failure keeps pages together (never
  loses one).
- Re-reading with ninfer instead of HyperQwen (`test/ninfer_check.py`): on a poorly photographed 4-page document the
  OCR↔Qwen agreement was identical on every page, ninfer fixed duplicated signature lines and a decimal comma, and
  on another document agreement was equal or better (e.g. 0.962 → 0.981). Both still misread very small print.
- Signal sends photos at 1152×2048 by default; "HD" quality (Signal settings) helps small print.

## Depends on
- `components/inference-ninfer` (Qwen4 with vision at `:8000`, image cap ~1 MP).
- `components/embeddings` (embedding server `:8091`) for Paperless' AI index.
- `components/signal` + Hermes (`components/hermes-core`); `components/backup` exports Paperless nightly.
- CPU/RAM: Paperless ~1–2 GB (limit 3 GB); archivki up to 6 GB / 10 CPUs while reading.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/paperless/compose.yaml` | `~/paperless/compose.yaml` | webserver + Postgres 17 + Redis, port 8095 |
| `host/paperless/secrets.env.example` | `~/paperless/secrets.env` | DB password, secret key, admin login |
| `host/archivki/Dockerfile`, `.dockerignore`, `compose.yaml` | `~/archivki/` | PaddleOCR 3.8 + paddlepaddle 3.2.2 (CPU) |
| `host/archivki/app/main.py`, `lesen.py`, `einordnen.py` | `~/archivki/app/` | poller / reader+validator / filer |
| `host/archivki/test/ninfer_check.py` | `~/archivki/test/` | optional: re-read documents into a temp dir and compare with the cached readings |
| `host/archivki/secrets.env.example` | `~/archivki/secrets.env` | token of Paperless user `archivki` |
| `hermes/plugins/archiv/` | `~/.hermes/plugins/archiv/` | `/archivan` … `/archivaus` mode + `segment.py` |
| `hermes/plugins/paperless/` | `~/.hermes/plugins/paperless/` | read-only tools, toolset `archiv` |
| `hermes/env.example` | append to `~/.hermes/.env` | `PAPERLESS_URL`, `PAPERLESS_TOKEN` (agent user) |
| `hermes/soul.md` | merge into `~/.hermes/SOUL.md` | archive rules |

## Install
1. Paperless:
   ```bash
   mkdir -p ~/paperless/{data,media,export,consume,pgdata,redis}
   cp components/archive-paperless/host/paperless/compose.yaml ~/paperless/
   cp components/archive-paperless/host/paperless/secrets.env.example ~/paperless/secrets.env && chmod 600 ~/paperless/secrets.env
   # fill secrets.env, replace <HOST> in compose.yaml
   cd ~/paperless && docker compose up -d      # first start migrates the DB (~1 min), UI on http://localhost:8095
   ```
2. In the Paperless UI (as the admin):
   - Tags (all **without owner**, i.e. shared): `KI geprüft`, `Bitte prüfen`, `KI-Fehler`, plus your own tags.
     Document types: your list (the reference setup started with 13 types and 12 tags). archivki only uses
     types/tags that exist; it may create correspondents (also owner-less).
   - User for the agent (e.g. named like the assistant): permissions *view* + *add* Document, *view* Tag,
     Correspondent, Document type, Note. Nothing else. Create its API token → `PAPERLESS_TOKEN` in `~/.hermes/.env`.
   - User `archivki`: *view* + *change* Document, *view* + *add* Correspondent, *view* Tag and Document type, *add*
     Note. **No delete.** API token → `~/archivki/secrets.env`.
   - Workflow "KI-Prüfung freigeben": trigger *Document Added* → action *Assignment* → grant user `archivki` view +
     change permissions. (Documents uploaded by the agent belong to the agent's user; this shares them.)
   - Leave Paperless' own AI auto-assignment workflow off once archivki runs (it was "KI-Sortierung").
3. archivki:
   ```bash
   mkdir -p ~/archivki/data && cp -r components/archive-paperless/host/archivki/. ~/archivki/
   mv ~/archivki/secrets.env.example ~/archivki/secrets.env && chmod 600 ~/archivki/secrets.env
   # fill PAPERLESS_TOKEN in secrets.env; set ARCHIVKI_RECIPIENTS (<OWNER_FULL_NAMES>) in compose.yaml
   docker volume create archivki-models
   cd ~/archivki && docker compose up -d --build
   ```
4. Hermes: copy `hermes/plugins/archiv` and `hermes/plugins/paperless` to `~/.hermes/plugins/`, add `archiv` and
   `paperless` to `plugins.enabled`, add the toolset `archiv` to `platform_toolsets.signal`, add the env lines, merge
   `hermes/soul.md`, restart Hermes. The plugin only accepts senders listed in `*_ALLOWED_USERS` (e.g.
   `SIGNAL_ALLOWED_USERS`), DMs only.

## Configuration
- archivki env: `ARCHIVKI_RECIPIENTS` (comma list of the owner's household names, never filed as sender),
  `ARCHIVKI_THREADS` (PaddleOCR CPU threads), `ARCHIVKI_DRY=1` (write results to `data/cache/<id>/dry.json` instead
  of Paperless), `ARCHIVKI_ONLY=12,13` / `ARCHIVKI_SKIP=…`, `ARCHIVKI_ONCE=1` (one pass, then exit),
  `ARCHIVKI_LLM_URL`, `ARCHIVKI_LLM_MODEL`.
- Thresholds in `main.py`: `CONFIRM = 0.9` (OCR↔Qwen number agreement), `SELF_AGREE = 0.97` (Qwen↔Qwen),
  `NATIVE_TEXT = 200` (a PDF page with that much own text is born-digital: its text is used as is).
- archiv plugin: `IDLE` 30 min (archive mode ends by itself), `ARCHIV_LLM_URL`/`ARCHIV_LLM_MODEL` for segment.py.
- Paperless AI index uses the embedding server; after changing the embedding model run
  `cd ~/paperless && docker compose exec webserver python3 manage.py document_llmindex rebuild`.
- Secrets (names only): `POSTGRES_PASSWORD`, `PAPERLESS_DBPASS`, `PAPERLESS_SECRET_KEY`, `PAPERLESS_ADMIN_USER`,
  `PAPERLESS_ADMIN_PASSWORD` (`~/paperless/secrets.env`); `PAPERLESS_TOKEN` (`~/archivki/secrets.env`, user
  archivki; and `~/.hermes/.env`, the agent's user — two different tokens).

## Verify
```bash
docker logs archivki | tail -3      # "archivki läuft (schreibt nach Paperless)"
docker logs paperless | tail -3
```
- Signal: `/archivan`, one photo of a letter (each page gets a 📄 reaction), `/archivaus` → "📥 1 Seite(n) erhalten…",
  after ~1–3 min "✅ Archiviert: 1 Dokument • <Titel> — <Absender> · <Art> · <Datum> (Nr. N, 1 S.)".
- `docker logs archivki` shows per page `OCR …s, Qwen …s, OCR↔Qwen [x, y]`.
- Ask the agent "Such im Archiv nach dem Brief von eben und sag mir das Datum" → it uses `archiv_suchen`/`archiv_lesen`.

## Rollback
- Stop the reader: `cd ~/archivki && docker compose down` (documents keep what was written; unread ones stay
  untagged). Re-enable Paperless' own AI workflow if you want automatic sorting again.
- Remove `archiv` / `paperless` from `plugins.enabled` and the `archiv` toolset; restart Hermes.

## Gotchas
- paddlepaddle **3.3.x crashes on CPU** with oneDNN (`ConvertPirAttribute2RuntimeAttribute`) → pinned 3.2.2.
- The models volume `archivki-models` is `external`: create it once, or `docker compose up` fails.
- archivki exiting after each batch shows up as container restarts: that is intended (frees ~2.5 GB). Per-page
  results are cached in `data/cache/<doc>/pageNNN.json`, so a restart resumes; failure counts in `data/fails.json`.
- Tags, document types and correspondents must be **owner-less (shared)**; otherwise the AI/archivki cannot assign
  them to documents owned by the agent's user.
- Paperless 3.6 tasks API: `status` is lowercase, the document id is in `related_document_ids`.
- Filing checks: a date is only used if it occurs in the text; a sender only if it occurs in the text and is not one
  of `ARCHIVKI_RECIPIENTS`; types/tags only from existing lists. Dropped values go into a note + "Bitte prüfen".
- The archiv plugin runs in `pre_gateway_dispatch`, i.e. **before** Hermes' own auth check, so it checks the sender
  against `*_ALLOWED_USERS` itself. It also yields the chat to an active Claude relay session if
  `http://host.docker.internal:8099/status` says so (optional `components/claude-relay`; unreachable = ignored).
- Upload waits ~2 min per document, at least 30 min per phase, then reports what is still in progress.
- Don't let the model move or rename files directly: Paperless stays the single source of truth.
