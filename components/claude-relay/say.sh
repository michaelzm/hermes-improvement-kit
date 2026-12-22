#!/bin/bash
# say.sh "text"  - a Claude session on this machine writes to the owner over Signal (from the assistant's number)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"; set -a; . ./relay.env; set +a
python3 - "$1" <<'PY'
import json, os, sys, urllib.request
body = json.dumps({"jsonrpc": "2.0", "id": "1", "method": "send", "params": {"recipient": [os.environ["OWNER_SIGNAL"]], "message": "🤖 Claude: " + sys.argv[1]}}).encode()
r = json.load(urllib.request.urlopen(urllib.request.Request(os.environ["SIGNAL_URL"].rstrip("/") + "/api/v1/rpc", body, {"Content-Type": "application/json"}), timeout=60))
print("sent" if r.get("result") else "failed: " + str(r.get("error"))[:200])
PY
