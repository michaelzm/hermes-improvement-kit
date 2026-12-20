# Benchmark results (2026-12-20, RTX 3090, quiet system)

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
