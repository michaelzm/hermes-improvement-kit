#!/bin/sh
# Applies this setup's per-bank Hindsight settings (idempotent) and prints the result.
#   sh bank-config.sh [bank]        (default bank: hermes; reads HINDSIGHT_API_KEY from ~/hindsight/.env, never prints it)
# enable_reranking=false: recall returns Hindsight's fused order (semantic + keyword + graph); the Hermes plugin's
# qwen_pick.py lets Qwen4 choose from the top 50. Graph retrieval stays ON (it found the "connecting" answers).
set -e
BANK="${1:-hermes}"
KEY=$(sed -n 's/^HINDSIGHT_API_KEY=//p' "$HOME/hindsight/.env")
API=http://127.0.0.1:8893/v1/default/banks/$BANK/config
curl -sf -m 20 -X PATCH "$API" -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
     -d '{"updates": {"enable_reranking": false, "enable_graph_retrieval": true}}' >/dev/null
curl -sf -m 20 "$API" -H "Authorization: Bearer $KEY" | python3 -c '
import json, sys
c = json.load(sys.stdin)["config"]
for k in ("enable_reranking", "enable_graph_retrieval", "enable_observations", "retain_extraction_mode", "audit_log_enabled"):
    print(f"{k} = {json.dumps(c.get(k))}")'
