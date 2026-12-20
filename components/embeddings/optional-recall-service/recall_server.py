#!/usr/bin/env python3
"""Recall: semantic + keyword long-term memory for the agent.

One SQLite file holds items (a conversation turn, a memory note, later an email or a document), their
chunks, each chunk's embedding (harrier-oss-v1-0.6b via the `embed` service) and an FTS5 keyword index.
Search fuses vector similarity and BM25 keyword rank (reciprocal rank fusion), so "car inspection" finds
"TÜV" by meaning and exact names/numbers still match by keyword.

API (JSON, Bearer token if RECALL_TOKEN is set):
  GET  /health                      status and counts
  POST /ingest   {"items": [...]}   add or update items, idempotent on ext_id
  POST /search   {"query": ...}     hybrid search with filters
  POST /delete   {"ext_id"|"ext_id_prefix"|"source": ...}
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

DB_PATH = os.environ.get("RECALL_DB", "/data/recall.sqlite3")
EMBED_URL = os.environ.get("EMBED_URL", "http://embed:8080/v1/embeddings")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "harrier-oss-v1-0.6b")
TOKEN = os.environ.get("RECALL_TOKEN", "")  # privacy-ok: read from the environment, no value here
QUERY_INSTRUCT = ("Instruct: Given a message from a user to their personal assistant, retrieve earlier "
                  "conversation passages, notes or emails that are relevant to it\nQuery: ")
CHUNK_CHARS = 1600          # ~400-500 tokens: precise hits, cheap to embed on the CPU
OVERLAP = 200
CANDIDATES = 50
RRF_K = 60
KEYWORD_WEIGHT = 0.5        # keyword rank counts half as much as meaning: it is there for names, numbers, rare words
STOPWORDS = set("""
a an and are as at be been but by can could did do does doing for from had has have how i if in into is it its
me my mine of on or our please should so that the their them then there these they this to was we were what
when where which who why will with would you your about again also any just like more much some than too very
user assistant tell give show know want need get got make let lets
der die das den dem des ein eine einer einen einem und oder aber ist sind war waren bin bist sein hat habe
haben hast ich du er sie es wir ihr mich mir dich dir sich mein meine meinen meinem meiner dein deine was wie
wo wann warum wer welche welcher welches mit von zu zum zur im in am an auf aus bei für fuer über ueber um
nicht noch schon auch nur so dass da dann denn doch mal bitte kann kannst können muss musst soll sollte
wird werden wurde gibt geht
""".split())
MAX_BODY = 20 * 1024 * 1024

log = logging.getLogger("recall")

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, ext_id TEXT NOT NULL UNIQUE, session_id TEXT,
  ts REAL NOT NULL, title TEXT, text TEXT NOT NULL, text_hash TEXT NOT NULL, meta TEXT, added REAL NOT NULL);
CREATE INDEX IF NOT EXISTS items_source_ts ON items(source, ts);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL, text TEXT NOT NULL, vec BLOB NOT NULL, model TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS chunks_item ON chunks(item_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
"""


class BadRequest(Exception):
    pass


# ---------------------------------------------------------------- embedding

def embed(texts: list[str], *, query: bool = False) -> np.ndarray:
    if query:
        texts = [QUERY_INSTRUCT + t for t in texts]
    out = []
    for i in range(0, len(texts), 16):
        body = json.dumps({"input": texts[i:i + 16], "model": EMBED_MODEL}).encode()
        req = urllib.request.Request(EMBED_URL, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.load(r)["data"]
        out.extend(d["embedding"] for d in sorted(data, key=lambda d: d["index"]))
    m = np.asarray(out, dtype=np.float32)
    m /= np.linalg.norm(m, axis=1, keepdims=True) + 1e-12
    return m


def chunk(text: str, title: str = "") -> list[str]:
    text = text.strip()
    if len(text) <= CHUNK_CHARS:
        return [text]
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        while len(para) > CHUNK_CHARS:                       # one huge paragraph: hard split with overlap
            if cur:
                parts.append(cur)
                cur = ""
            cut = para.rfind(" ", CHUNK_CHARS - 300, CHUNK_CHARS)
            cut = cut if cut > 0 else CHUNK_CHARS
            parts.append(para[:cut])
            para = para[max(cut - OVERLAP, 1):]
        if len(cur) + len(para) + 2 > CHUNK_CHARS and cur:
            parts.append(cur)
            cur = cur[-OVERLAP:].split(" ", 1)[-1] + "\n\n" + para  # carry a little context over
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur.strip():
        parts.append(cur)
    head = f"[{title.strip()[:200]}]\n" if title.strip() else ""
    return [parts[0]] + [head + p for p in parts[1:]]


# ---------------------------------------------------------------- store

class Store:
    def __init__(self, path: str):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self.lock = threading.RLock()
        self._load()

    def _load(self):
        rows = self.db.execute(
            "SELECT c.id, c.item_id, c.vec, i.ts, i.source, IFNULL(i.session_id,'') FROM chunks c "
            "JOIN items i ON i.id = c.item_id WHERE c.model = ? ORDER BY c.id", (EMBED_MODEL,)).fetchall()
        n = len(rows)
        self.cap = max(1024, n * 2)
        dim = len(rows[0][2]) // 4 if rows else 1024
        self.mat = np.zeros((self.cap, dim), dtype=np.float32)
        self.cid = np.zeros(self.cap, dtype=np.int64)
        self.iid = np.zeros(self.cap, dtype=np.int64)
        self.ts = np.zeros(self.cap, dtype=np.float64)
        self.src: list[str] = []
        self.sess: list[str] = []
        for k, (cid, iid, vec, ts, src, sess) in enumerate(rows):
            self.mat[k] = np.frombuffer(vec, dtype=np.float32)
            self.cid[k], self.iid[k], self.ts[k] = cid, iid, ts
            self.src.append(src)
            self.sess.append(sess)
        self.alive = np.ones(self.cap, dtype=bool)
        self.n = n
        stale = self.db.execute("SELECT COUNT(*) FROM chunks WHERE model != ?", (EMBED_MODEL,)).fetchone()[0]
        log.info("loaded %d chunks (%d embedded with another model: re-ingest to search them)", n, stale)

    def _append(self, cid, iid, vec, ts, src, sess):
        if self.n == self.cap:
            self.cap *= 2
            for name in ("mat", "cid", "iid", "ts", "alive"):
                arr = getattr(self, name)
                new = np.zeros((self.cap,) + arr.shape[1:], dtype=arr.dtype)
                new[: self.n] = arr[: self.n]
                setattr(self, name, new)
        k = self.n
        self.mat[k], self.cid[k], self.iid[k], self.ts[k], self.alive[k] = vec, cid, iid, ts, True
        self.src.append(src)
        self.sess.append(sess)
        self.n += 1

    def _forget_items(self, item_ids: list[int]):
        if not item_ids:
            return
        self.alive[: self.n][np.isin(self.iid[: self.n], item_ids)] = False
        q = ",".join("?" * len(item_ids))
        self.db.execute(f"DELETE FROM chunks WHERE item_id IN ({q})", item_ids)
        self.db.execute(f"DELETE FROM items WHERE id IN ({q})", item_ids)

    # -- API operations

    def ingest(self, items: list[dict]) -> dict:
        stats = {"added": 0, "updated": 0, "skipped": 0, "chunks": 0}
        for it in items:
            source, ext_id, text = str(it.get("source") or "").strip(), str(it.get("ext_id") or "").strip(), \
                str(it.get("text") or "").strip()
            if not source or not ext_id or not text:
                raise BadRequest("each item needs source, ext_id and text")
            ts = float(it.get("ts") or time.time())
            title, sess = str(it.get("title") or "")[:300], str(it.get("session_id") or "")
            h = hashlib.sha256(text.encode()).hexdigest()
            with self.lock:
                old = self.db.execute("SELECT id, text_hash FROM items WHERE ext_id=?", (ext_id,)).fetchone()
            if old and old[1] == h:
                with self.lock:
                    other = self.db.execute("SELECT COUNT(*) FROM chunks WHERE item_id=? AND model != ?",
                                            (old[0], EMBED_MODEL)).fetchone()[0]
                if not other:                                  # same text, current model: nothing to do
                    stats["skipped"] += 1
                    continue
            parts = chunk(text, title)
            vecs = embed(parts)                                # slow part: outside the lock
            with self.lock:
                self.db.execute("BEGIN")
                try:
                    if old:
                        self._forget_items([old[0]])
                    cur = self.db.execute(
                        "INSERT INTO items(source, ext_id, session_id, ts, title, text, text_hash, meta, added) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (source, ext_id, sess, ts, title, text, h, json.dumps(it.get("meta") or {}), time.time()))
                    iid = cur.lastrowid
                    new = []
                    for idx, (p, v) in enumerate(zip(parts, vecs)):
                        c = self.db.execute("INSERT INTO chunks(item_id, idx, text, vec, model) VALUES (?,?,?,?,?)",
                                            (iid, idx, p, v.tobytes(), EMBED_MODEL))
                        new.append((c.lastrowid, v))
                    self.db.execute("COMMIT")
                except Exception:
                    self.db.execute("ROLLBACK")
                    raise
                for cid, v in new:
                    self._append(cid, iid, v, ts, source, sess)
            stats["updated" if old else "added"] += 1
            stats["chunks"] += len(parts)
        return stats

    def delete(self, req: dict) -> dict:
        with self.lock:
            if req.get("ext_id"):
                rows = self.db.execute("SELECT id FROM items WHERE ext_id=?", (str(req["ext_id"]),)).fetchall()
            elif req.get("ext_id_prefix"):
                rows = self.db.execute("SELECT id FROM items WHERE substr(ext_id,1,?)=?",
                                       (len(req["ext_id_prefix"]), str(req["ext_id_prefix"]))).fetchall()
            elif req.get("source"):
                rows = self.db.execute("SELECT id FROM items WHERE source=?", (str(req["source"]),)).fetchall()
            else:
                raise BadRequest("give ext_id, ext_id_prefix or source")
            ids = [r[0] for r in rows]
            self.db.execute("BEGIN")
            self._forget_items(ids)
            self.db.execute("COMMIT")
        return {"deleted": len(ids)}

    def search(self, req: dict) -> dict:
        query = str(req.get("query") or "").strip()
        if not query:
            raise BadRequest("query is required")
        k = max(1, min(int(req.get("k") or 8), 30))
        since, until = req.get("since"), req.get("until")
        sources = req.get("sources") or None
        exclude_session = str(req.get("exclude_session") or "")
        min_cosine = float(req.get("min_cosine") or 0.0)
        t0 = time.monotonic()
        qv = embed([query], query=True)[0]
        with self.lock:
            n = self.n
            mask = self.alive[:n].copy()
            if since:
                mask &= self.ts[:n] >= float(since)
            if until:
                mask &= self.ts[:n] <= float(until)
            if sources:
                mask &= np.array([s in sources for s in self.src[:n]], dtype=bool) if n else mask
            if exclude_session:
                mask &= np.array([s != exclude_session for s in self.sess[:n]], dtype=bool) if n else mask
            cos = self.mat[:n] @ qv if n else np.zeros(0, dtype=np.float32)
            cos_m = np.where(mask, cos, -2.0)
            top = np.argsort(-cos_m)[:CANDIDATES]
            vec_rank = {int(self.cid[i]): r for r, i in enumerate(top) if cos_m[i] > -2.0}
            pos = {int(self.cid[i]): i for i in range(n) if mask[i]}
            words = [w for w in re.findall(r"\w{2,}", query.lower()) if w not in STOPWORDS][:30]
            kw_rank: dict[int, int] = {}
            if words:
                match = " OR ".join('"' + w.replace('"', "") + '"' for w in words)
                rows = self.db.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH ? "
                                       "ORDER BY bm25(chunks_fts) LIMIT ?", (match, CANDIDATES * 4)).fetchall()
                for (cid,) in rows:
                    if cid in pos and len(kw_rank) < CANDIDATES:
                        kw_rank[cid] = len(kw_rank)
            fused: dict[int, float] = {}
            for cid, r in vec_rank.items():
                fused[cid] = fused.get(cid, 0) + 1 / (RRF_K + r)
            for cid, r in kw_rank.items():
                fused[cid] = fused.get(cid, 0) + KEYWORD_WEIGHT / (RRF_K + r)
            ranked = sorted(fused, key=lambda c: -fused[c])
            results, seen_items = [], set()
            for cid in ranked:
                c = float(cos[pos[cid]])
                if c < min_cosine:
                    continue
                row = self.db.execute(
                    "SELECT c.text, c.idx, i.id, i.source, i.ext_id, i.session_id, i.ts, i.title, i.meta "
                    "FROM chunks c JOIN items i ON i.id=c.item_id WHERE c.id=?", (cid,)).fetchone()
                if not row or row[2] in seen_items:
                    continue
                seen_items.add(row[2])
                results.append({
                    "text": row[0], "chunk": row[1], "source": row[3], "ext_id": row[4], "session_id": row[5],
                    "ts": row[6], "date": time.strftime("%Y-%m-%d %H:%M", time.localtime(row[6])),
                    "title": row[7], "meta": json.loads(row[8] or "{}"),
                    "cosine": round(c, 4), "fused": round(fused[cid], 5),
                    "matched": "both" if cid in vec_rank and cid in kw_rank else
                               "meaning" if cid in vec_rank else "keywords"})
                if len(results) >= k:
                    break
        return {"results": results, "took_ms": int((time.monotonic() - t0) * 1000)}

    def health(self) -> dict:
        with self.lock:
            items = dict(self.db.execute("SELECT source, COUNT(*) FROM items GROUP BY source").fetchall())
            return {"status": "ok", "model": EMBED_MODEL, "chunks": int(self.alive[: self.n].sum()), "items": items}


STORE: Store


class Handler(BaseHTTPRequestHandler):
    server_version = "recall/1.0"

    def log_message(self, fmt, *args):
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if not TOKEN:
            return True
        return self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

    def do_GET(self):
        if self.path.rstrip("/") == "/health":
            return self._json(200, STORE.health()) if self._authorized() else self._json(200, {"status": "ok"})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._authorized():
            return self._json(401, {"error": "unauthorized"})
        route = {"/ingest": lambda r: STORE.ingest(r.get("items") or []),
                 "/search": STORE.search, "/delete": STORE.delete}.get(self.path.rstrip("/"))
        if route is None:
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            return self._json(413, {"error": "bad body size"})
        t = time.monotonic()
        try:
            out = route(json.loads(self.rfile.read(length)))
        except (BadRequest, ValueError, TypeError) as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            log.exception("%s failed", self.path)
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        if self.path.startswith("/ingest"):
            log.info("ingest %s in %.1fs", out, time.monotonic() - t)
        elif self.path.startswith("/search"):
            log.info("search: %d results in %d ms", len(out["results"]), out["took_ms"])
        self._json(200, out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    STORE = Store(DB_PATH)
    port = int(os.environ.get("PORT", "8092"))
    log.info("recall on :%d, db %s, embeddings %s", port, DB_PATH, EMBED_URL)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
