# Benchmark results (RTX 3090, 350 W, quiet system)

- [Qwen4 or Muse Glimmer 1.5?](#qwen4-or-muse-glimmer-15-2026-12-24) (2026-12-24)
- [ninfer-all releases](#ninfer-all-releases-qwen4)
- [ninfer-all or HyperQwen?](#ninfer-all-or-hyperqwen-2026-12-20) (2026-12-20)

## Qwen4 or Muse Glimmer 1.5? (2026-12-24)

Qwen4-35B-A3B UD-IQ4_XS against Muse Glimmer 1.5 30B NVFP4 (with its DFlash2 drafter), both on ninfer-all. `bench/suite/suite.py LABEL` runs jobs modelled on
what a Hermes box does all day, and checks every answer with rules. Only the German texts needed judges: two AI judges who did not know which model wrote what.

**Tokens per second mislead here, in both directions.** Muse needs fewer tokens per job when it thinks little, but reads and writes slower. What counts is the time
until a job is finished correctly:

| Whole jobs | Qwen4 (thinking high) | Muse high | Muse medium | **Muse low** | Muse off |
|---|---|---|---|---|---|
| Agent jobs with several tool calls, solved | 13/15 | 14/15 | 13/15 | **15/15** | 12/15 |
| … seconds per job (median) | **1.9** | 10.2 | 7.2 | 5.5 | 4.9 |
| … tokens per job | 502 | 1,132 | 655 | 538 | 367 |
| Single tool calls, solved (52) | 52 · 0.46 s | 52 · 4.0 s | 52 · 3.0 s | 52 · 1.75 s | 52 · 1.4 s |
| Small programs that pass their tests (6) | 4 · 3.6 s | 5 · 35 s | 5 · 15.5 s | 5 · 6.9 s | |
| Reasoning tasks (20) | 20 · 1.4 s | 20 · 11 s | 20 · 7.2 s | 18 · 3.3 s | |
| Exact instructions (10) | 9 · 0.6 s | 10 · 7.8 s | | 10 · 2.6 s | 9 · 0.7 s |
| Four real questions to Hermes, all together | **34–38 s** | 117 s | | 105 s | |
| Eight more, checked against the source (home, archive, web, an invoice photo) | 8 · 8–13 s each, one 260 s | | | 8 · 9–50 s each, median 26 s | |

| Reading images | Qwen4 | Qwen4, thinking | Muse | Muse, thinking low |
|---|---|---|---|---|
| Questions about 36 details in real photos: departure boards, timetables, receipts, signs, wine labels, clocks | 28 · 0.7 s | **32 · 1.9 s** | 30 · 4.1 s | **32 · 4.8 s** |
| Questions about charts, a calendar, a timetable and a chat (15) | 12 · 0.4 s | 14 · 1.6 s | 11 · 2.5 s | **15 · 4.5 s** |
| 20 photographed letters and bills, transcribed without OCR help: numbers found / words found | 82 % / 74 % · **5.7 s** | | 86 % / 79 % · 19.4 s | |

The letters are compared with the archive's text, which PaddleOCR and Qwen4 made together, so Muse's small lead there is rather underrated. For questions about images
thinking pays off with both models. With it they read equally well, and Qwen4 needs a third to 40 % of the time.

| Helper jobs (thinking off in both) | Qwen4 | Muse |
|---|---|---|
| Understand a chat reply (20) | 18 · 0.33 s | 20 · 1.5 s |
| Pick the useful memories (23): right one kept / share of useful ones | 23 / 72 % · 0.17 s | 23 / 94 % · 1.7 s |
| Extract facts to remember (20) | 19 · 0.5 s | 18 · 1.6 s |
| Letters and invoices from rendered pages: fields right (229) | 218 · 1.5 s | 219 · 5.6 s |
| Book spines read completely right (100) | 65 · 1.6 s | 65 · 7.4 s |
| Knows who wrote a book, without looking it up (20) | 19 | 14 |
| Questions about 45k / 100k tokens of text (8 each) | 8 / 8 | 8 / 7 |

| German writing: 8 texts, both judges, other order each time | Muse high | Muse low | Muse off | Qwen4 |
|---|---|---|---|---|
| Language (1–10) | **7.9** | 7.7 | 7.3 | 5.2 |
| Content (1–10) | **7.6** | 7.1 | 6.7 | 5.7 |
| Mistakes in 8 texts | **11.5** | 11.5 | 15.5 | 28.5 |
| Ranked before Qwen4 | 15 of 16 | 12 of 16 | 12 of 16 | |

| Raw speed | Qwen4 | Muse |
|---|---|---|
| Reading a prompt, tok/s (1k / 8k / 25k / 60k tokens) | 5,827 / 6,442 / 6,698 / 6,624 | 1,137 / 1,211 / 1,216 / 1,159 |
| First token after 25k / 60k new tokens | 3.9 s / 9.5 s | 19.2 s / 48.3 s |
| Next turn of a 60k chat (cached) | 0.10 s | 0.37 s |
| Writing German / code / copying, tok/s | 215 / 351 / 532 | 57 / 143 / 279 |
| VRAM | 23.8 GB | 21.3 GB |
| Context with this card | 262,144 | 262,144 |

Small samples: a difference of one or two tasks means nothing. The German result is consistent across both judges and all three Muse settings.

### Understanding, German and long context (second round, 2026-12-24)

More German, mail, websites and knowledge, and contexts up to 200k tokens. The tasks are in [`suite/`](suite) (`--parts new`) and stay fixed for later models.

| | Qwen4 (thinking high) | Muse (thinking low) |
|---|---|---|
| German grammar, 234 checks: cases, endings, articles, plurals, verbs, prepositions, rewriting, correcting, idioms, dialect | 218 and 213 · 0.7 s | 220 · 2.5 s |
| **20 everyday German texts, two blind judges, 40 votes** | 14 | **26** |
| … language errors the judges marked, both together (words written) | 70 (2,141) | **34** (1,134) |
| A mailbox of 152 mails with threads that change: 14 questions, 6 drafts | 18 and 19 of 20 · 3–4 s | 18 and 18 of 20 · 3.5 s |
| Five jobs on simulated websites, twice: conditions, booking, timetable, login wall, hidden instructions | 8 and 8 of 10 · **6 s** | **10 and 10 of 10** · 14 s |
| 40 general questions, 10 with a false premise | 48 and 48 of 50 · 0.7–1.6 s | 49 of 50 · 2.2 s |
| 16 questions about ~60k / ~120k / ~200k tokens, half of them combining distant facts | 16 / 16 / 16 | 16 / 16 / 16 |
| First answer about the ~200k text (207k / 183k tokens: the tokenizers differ) | **46 s** | 189 s |
| The next question about it | **0.7 s** (see the note on the cache) | 2.7 s |

- **Muse writes the better German, but not because of grammar.** In strict exercises both are level. In free text Qwen4 pads more and lets odd compounds and English words
  slip in ("meist little bis gar kein Zins"); Muse says less and says it cleaner. Per written word the number of errors is about the same.
- **Both lose nothing over 200k tokens** in this test, with the KV cache in int8.
- **Set Muse to temperature 0.3.** Its release default is 1.0. Same 20 tasks, both models at 0.3, one blind judge: Muse 13 to 7, language errors **7 to 29**, factual errors 6 to 18.
  Qwen4 ran at 0.7 before; lowering it did not help.
- **More thinking does not help Muse:** with `high` the mailbox scored 18 of 20 again, at 19 s an answer instead of 3.5 s.
- **Qwen4's weak spot on websites** is keeping several conditions in mind: "the best rated rain jacket in M under 80 € with at least 50 ratings" went wrong 4 of 4 times, Muse got it every time.
- **Cache size decides how long chats feel.** With `--host-cache-mib 2048` Qwen4 read a 207k chat again for every answer (40 s); with 4096 the next answer comes after 0.7 s.
- `--prefix-cache-file` (keep the cache across restarts) is not worth it here: Muse is not supported, and for Qwen4 saving 2 GB to a SATA SSD took over a minute to save 7 s of reading.

## ninfer-all releases (Qwen4)

| | before 2026-12-24 | 2026-12-24.3 | 2026-12-24.5 |
|---|---|---|---|
| Reading 8k / 25k / 60k, tok/s | 6,006 / 6,286 / 6,187 | 6,618 / 6,731 / 6,540 | 6,442 / 6,698 / 6,624 |
| First token after 60k new tokens | 10.2 s | 9.7 s | 9.5 s |
| Next turn of a 60k chat | 0.19 s | 0.10 s | 0.10 s |
| Writing German / code / copying, tok/s | 195 / 328 / 491 | 224 / 341 / 532 | 215 / 351 / 532 |
| Two requests at once, tok/s together | 236 | 279 | 269 |
| Short answer about an image | 0.74 s | 0.41 s | 0.38 s |
| Answers | same | same | same |

## ninfer-all or HyperQwen? (2026-12-20)

`bench.py LABEL` sends the same requests to whichever Qwen4 server listens on :8000 and writes
`results-LABEL.json` (not committed; this file summarises them). The invoice image is synthetic
(`make_image.py` renders `rechnung.txt` to `rechnung.png`; no real data).

Columns: HyperQwen = the previous server (patched vLLM, vision preset, no MTP).
ninfer = this component (MTP drafting + vision, 262k context, table locked in RAM).
ninfer+template = the final setup with the preserve_thinking-off chat template.

| Test (what it stands for) | HyperQwen | ninfer | ninfer+template | Check |
|---|---|---|---|---|
| German prose, 3 texts, decode tok/s (Hermes chat) | 142 / 170 / 169 | 231 / 228 / 214 | 215 / 227 / 208 | no CJK chars in any |
| Reasoning, decode tok/s | 194 | 333 | 315 | all correct |
| OCR-text correction, decode tok/s (archivki) | 194 | 512 | 508 | similarity 1.0, all numbers |
| Invoice image transcription, decode tok/s | 188 | 476 | 477 | similarity 0.92-0.93, all numbers |
| Tool call, decode tok/s (Hermes tools) | 203 | 448 | 406 | all correct |
| JSON schema, decode tok/s (Hindsight extraction) | 182 | 389 | 388 | all valid |
| 25k-token prompt, time to first token | 4.65 s | 3.88 s | 3.89 s | fact found |
| Same prompt again (prefix cache), TTFT | 0.05 s | 0.03 s | 0.03 s | |
| 2 requests at once, aggregate tok/s | 260 | 279 | 257 | |

Other measurements:
- Startup: ~47 s with the table read through the page cache (~75 s when the table is locked first);
  HyperQwen needed ~4 min.
- Context: 262,144 tokens per request (HyperQwen vision preset: 131,072).
- The n-gram table must be in RAM: uncached reads from a SATA SSD dropped decode to ~80 tok/s.
- Chat template fix: a conversation with old reasoning in its history went from 1,253 to 53 prompt tokens;
  an explicit `preserve_thinking: true` still gives 1,253. Speed unchanged.
- Cache safety of side requests: a 44k-token conversation was still served 100% from the prompt cache on its
  next turn after two unrelated one-shot requests (memory rewrite + pick) in between (0.17 s).
- Document reader (archivki) re-read on real scans: OCR/Qwen agreement equal or better than HyperQwen
  (one page 0.962 -> 0.981); both models misread the same small-print names.
- German slips ("Morgs", "Zeitplatz") occur on both servers at a similar rate: a model limit (3B active
  parameters, 4-bit), not a server problem.
