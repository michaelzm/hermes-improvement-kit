"""Minimal Hindsight recall client for the eval (stdlib only). Key from env HINDSIGHT_API_KEY or ~/hindsight/.env."""
import json, os, urllib.request
from pathlib import Path

API = os.environ.get("HINDSIGHT_URL", "http://127.0.0.1:8893")
BANK = os.environ.get("HINDSIGHT_BANK", "hermes")


def _key() -> str:
    if os.environ.get("HINDSIGHT_API_KEY"):
        return os.environ["HINDSIGHT_API_KEY"]
    env = Path.home() / "hindsight/.env"
    for line in env.read_text().splitlines():
        if line.startswith("HINDSIGHT_API_KEY="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("HINDSIGHT_API_KEY not found")


def recall(query: str, *, types=("observation",), min_semantic=0.4, budget="mid", max_tokens=8192, trace=False) -> dict:
    """Same request the Hermes plugin sends. trace=True adds per-arm ranks (semantic, bm25, graph, temporal)."""
    body = {"query": query, "budget": budget, "max_tokens": max_tokens, "trace": trace}
    if types:
        body["types"] = list(types)
    if min_semantic is not None:
        body["min_scores"] = {"semantic": min_semantic}
    req = urllib.request.Request(f"{API}/v1/default/banks/{BANK}/memories/recall", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", "Authorization": f"Bearer {_key()}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)
