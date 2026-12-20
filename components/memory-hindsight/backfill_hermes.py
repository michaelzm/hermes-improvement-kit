#!/usr/bin/env python3
"""Import existing Hermes conversations into the local Hindsight bank (default "hermes").

Pairs each user message with the final answer before the next user message, from a consistent snapshot of
~/.hermes/state.db. document_id = hermes:<session>:<n>, so re-running replaces rather than duplicates.
    python3 -I backfill_hermes.py [--sources signal,telegram] [--bank hermes]
Only import real chat sources: CLI sessions are usually setup tests and would become "facts" about the owner.
Extraction runs on the local model and takes ~1-3 s per turn.
"""
import argparse, json, sqlite3, tempfile, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

HOME = Path.home()
ap = argparse.ArgumentParser()
ap.add_argument("--sources", default="signal")
ap.add_argument("--bank", default="hermes")
a = ap.parse_args()
key = [l.split("=", 1)[1].strip() for l in (HOME / "hindsight/.env").read_text().splitlines() if l.startswith("HINDSIGHT_API_KEY=")][0]
sources = [s for s in a.sources.split(",") if s]
with tempfile.TemporaryDirectory() as tmp:
    snap = sqlite3.connect(Path(tmp) / "s.db")
    src = sqlite3.connect(f"file:{HOME / '.hermes/state.db'}?mode=ro", uri=True); src.backup(snap); src.close()
    sess = snap.execute(f"SELECT id FROM sessions WHERE source IN ({','.join('?'*len(sources))}) ORDER BY started_at", sources).fetchall()
    items = []
    for (sid,) in sess:
        rows = snap.execute("SELECT role, content, tool_calls, timestamp FROM messages WHERE session_id=? AND role IN ('user','assistant') ORDER BY id", (sid,)).fetchall()
        user, ts, ans, n = None, None, "", 0
        for role, content, tc, t in rows + [("user", None, None, None)]:
            if role == "user":
                if user and user.strip():
                    n += 1
                    items.append({"content": f"User: {user.strip()[:12000]}\n\nAssistant: {ans.strip()[:12000]}",
                                  "timestamp": datetime.fromtimestamp(ts, timezone.utc).isoformat(),
                                  "context": "Chat conversation between the user and their personal assistant",
                                  "document_id": f"hermes:{sid}:{n}"})
                user, ts, ans = content, t, ""
            elif content and not tc:
                ans = content
print(f"{len(sess)} sessions, {len(items)} turns -> bank {a.bank}")
t0 = time.time()
for it in items:
    req = urllib.request.Request(f"http://127.0.0.1:8893/v1/default/banks/{a.bank}/memories", method="POST",
        data=json.dumps({"items": [it], "async": False}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    urllib.request.urlopen(req, timeout=600).read()
print(f"done in {time.time()-t0:.0f}s")
