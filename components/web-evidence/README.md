# web-evidence

> Web search that hands the model the few sections that answer the question, picked from dozens of pages in about two
> seconds and ranked on your own CPU. A self-hosted take on what Microsoft Web IQ and Exa sell as "grounding".

## Why
A local 30B model has no fresh knowledge, so its answers are only as good as what the search puts in front of it. Normal
`web_search` returns ten links with two-line previews: often the answer is not in them, and the model either opens whole
pages (slow, thousands of tokens) or guesses. Working backwards from "the model needs the right 3,000 characters":

1. **Ask several indexes at once.** Your own SearXNG plus the free, keyless agent endpoints of Exa and Parallel. The last
   two return text excerpts, so a page counts even when the site refuses automated readers (16-30 % of result pages do).
2. **Rank sections, not pages.** Everything is cut into sections of about 600 characters (whole sentences, with the heading
   above them; tables repeat their first row). A small cross-encoder ([hs-rerank-1](https://huggingface.co/hindsight-ai/hs-rerank-1),
   MIT, 160 MB, CPU) reads *question + section* together; BM25 word matching is mixed in for model names and numbers.
3. **Rank by the question, not by the search words.** The plugin passes the owner's full sentence to the local service. It
   never leaves the machine; the search engines get only the search words.
4. **Read pages only when needed.** If fewer than two pages fit well, up to 14 pages are loaded at once and ranked too.
5. **Say when nothing fits.** The ranking score separates "answer is here" from "nothing found" well enough for a warning:
   the model is told to search again with other words instead of guessing.

**Results** on 49 questions never used for tuning (34 from the news of the last weeks, 6 product questions, 9 from SimpleQA). The same
local 30B model answers once, only from what the search returned; graded against the known answer, all gradings read by hand:

| What the model gets | Right | Wrong | "Not found" | Search time, median / 90 % | Prompt tokens |
|---|---|---|---|---|---|
| Plain SearXNG previews (10 results) | 29 | 5 | 15 | about 1 s | 940 |
| First version: reads the first 8 result pages, ranks passages | 41 | 3 | 5 | 4.1 / 5.9 s, plus SearXNG | 1,580 |
| **web-evidence** | **45** | 4 | 0 | **1.9 / 3.8 s, all included** | 1,250 |

Read it with care: 49 questions are few, and the step from 41 to 45 could partly be luck; the step from 29 is not. The four wrong
answers were all cases where sources contradict each other (price today or at the time of the test, release in the US or in Germany).

What did *not* help, so you can skip it: a second, larger reranker on the best 50 sections (Lupe, Horizon-Labs small and base:
no gain, 2-7 times as slow), rewarding novelty (MMR), a fourth index (Keenable), a second query in the same call, a faster
HTML parser (parsing takes 0.02-0.07 s a page).

**Firecrawl as the page reader?** Tested self-hosted (December 2026, 5 containers), same questions, same ranking, only the reader
swapped: the answer reached the evidence for 39 of 43 questions instead of 40, and for 33 instead of 34 when the indexes' excerpts were
left out. A page took 1-2 s instead of 0.1 s, the stack 3-4 GB RAM. On 60 pages both can read, both kept the answer 60 times. Its real extra is a
browser for the roughly 2 % of result pages that are empty without scripts; `web_extract` asks Exa for those. The test was still worth it: it showed
that this reader cut PDFs at 4 MB and lost much of the text on shop and table pages. Both are fixed.

What was slow in reality: **DNS**. A home router silently dropped 10-17 % of the lookups when 20 new names came at once, and
every lost one cost 4-5 seconds. With DNS-over-HTTPS on one open connection the 90th percentile for loading a page fell
from 10 s to 1.5 s.

## Depends on
- `host` (SearXNG on :8888 with JSON output), `hermes-core`. Docker, about 0.5 GB RAM (limit 1.5 GB), 6 CPU threads for about a second per
  search, no GPU. Port 8102.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/web-evidence/` | `~/web-evidence/` | the service: `app.py` (steps, endpoints), `sources.py`, `net.py` (safe loading, DNS), `pages.py` (page → sections), `rank.py` |
| `hermes/plugins/web_evidence/` | `~/.hermes/plugins/web_evidence/` | search and extract provider, note on where facts come from |
| `tests/` | — | `guard.py` (31 attempts to reach private addresses), `calibrate.py` (live check), `plugin_test.py`, `pages_test.py` |

## Install
```bash
# run from this folder (components/web-evidence)
cp -r host/web-evidence ~/ && cd ~/web-evidence && sh get-model.sh && docker compose up -d --build
curl -s http://127.0.0.1:8102/            # {"status": "ok", ...}
cd - && cp -r hermes/plugins/web_evidence ~/.hermes/plugins/
sed -i 's/<OWNER_NAME>/YourName/g' ~/.hermes/plugins/web_evidence/__init__.py
```
In `~/.hermes/config.yaml` add `web_evidence` to `plugins.enabled` and set:
```yaml
web:
  search_backend: web_evidence
  extract_backend: web_evidence
  cache_enabled: false      # results depend on the question, Hermes' cache only knows the address
```
Restart Hermes. For the persona file (`SOUL.md`), one rule is enough: *"web_search already reads the pages. If the passages marked
FROM THE PAGE answer the question, answer. Read a page with web_extract when something is open or sources disagree. Results marked
PREVIEW ONLY were not read."*

## Configuration
- `SOURCES` in `docker-compose.yml`: who gets the search words. `searxng,exa,parallel` is the default; `searxng` alone keeps them
  with your own instance (and the engines it asks) but costs accuracy: 38 instead of 47 of 49 tuning questions right.
- `SURE` / `WEAK` (4.5 / 3.0): below `SURE` pages are read as well, below `WEAK` the model is told that nothing fits. Check with
  `tests/calibrate.py` after changing the ranking model.
- API: `POST /search {"query", "question", "budget", "limit"}` and `POST /read {"urls", "question", "full"}`. A long page comes back
  as the sections that fit the question plus its other headings; `#full` at the end of an address gives the whole page.
- The plugin also adds a note per message: say whether an answer comes from the web, from memory or from general knowledge, plus a
  15-day calendar (models miscount weekdays). The example phrases are German; translate `ORIGIN` and `SAY`.

## Verify
```bash
python3 tests/calibrate.py                # answers missing: 0-1 of 15, invented things taken for real: 0-2 of 10
python3 tests/plugin_test.py ~/.hermes/plugins/web_evidence/__init__.py      # PROBLEMS: 0
docker run --rm -v "$PWD/tests:/t:ro" web-evidence:3 python -W ignore /t/pages_test.py /app                 # PROBLEMS: 0
docker run --rm -v "$PWD/tests:/t:ro" web-evidence:3 python -W ignore /t/guard.py /app                      # PROBLEMS: 0
docker logs --tail 5 web-evidence         # sections, best score, seconds; never the words
```
Then ask the agent something from this week's news.

## Rollback
`web.search_backend: searxng`, `web.extract_backend: exa`, `web.cache_enabled: true`, restart Hermes, `docker compose down` in
`~/web-evidence`. If only the service is down, the plugin falls back to plain SearXNG and Exa previews by itself.

## Gotchas
- **The free endpoints are a courtesy**, without a promise. They answer HTTP 429 under load: the service then leaves that source
  alone for 90 seconds. If they disappear, SearXNG plus reading pages remains.
- **Web pages are hostile input.** Only public addresses on ports 80/443 are contacted, checked on the address really connected to
  and again after every redirect; no scripts are run; the container is read-only without privileges. A site that refuses automated
  readers is left alone.
- **A page that sends one byte at a time** kept a reader busy far beyond its limit, because httpx collects a full block before
  handing it over (`iter_bytes(65536)`). Use `iter_bytes()` and check the clock on every piece.
- **"Search again" needs an end.** Told so after every weak result, the model searched seven times for a product that does not exist. The
  plugin counts: from the third weak result in one turn the note says stop, and say that you found nothing.
- **glibc keeps freed memory**: 1.15 GB in use after some load, 0.42 GB with one `malloc_trim(0)` after each request.
- **Hermes' own web cache returns the wrong excerpt** when a second question concerns the same page: `web.cache_enabled: false`.
- **Half sentences make the model name the wrong person.** Cut only at sentence ends ("Dr.", "24. December" are not ends).
- **Plugin hooks run in their own context**: a contextvar set in `pre_llm_call` is gone when the search runs. The question is
  handed over in a dict, through `pre_tool_call`.
- `hermes -z` uses the plugins of the running gateway: restart Hermes before testing a change.
