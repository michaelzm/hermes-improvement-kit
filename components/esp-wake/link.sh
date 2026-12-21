#!/bin/sh
# Link a new Signal device "esp-wake" to the assistant's account and keep ONLY its login (device.env).
# The temporary signal-cli data (with the account's master keys) is deleted at the end.
# Needs the running signal-cli daemon (approves the link via JSON-RPC addDevice on 127.0.0.1:8096).
# Old device: remove it first via JSON-RPC removeDevice {"deviceId": N} (listDevices shows the ids).
set -eu
D=$(dirname "$(readlink -f "$0")"); T="$D/.link-tmp"; IMG=${SIGNAL_CLI_IMAGE:-signal-cli:0.14.11}
umask 077; rm -rf "$T"; mkdir -p "$T"
docker run --rm --name esp-wake-link -v "$T:/data" "$IMG" link -n esp-wake > "$T/out" 2>&1 &
for i in $(seq 1 30); do grep -q 'sgnl://' "$T/out" 2>/dev/null && break; sleep 1; done
uri=$(grep -o 'sgnl://[^ ]*' "$T/out" | head -1); [ -n "$uri" ] || { cat "$T/out"; exit 1; }
python3 -c 'import json,sys,urllib.request; print(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8096/api/v1/rpc", data=json.dumps({"jsonrpc":"2.0","id":1,"method":"addDevice","params":{"uri":sys.argv[1]}}).encode(), headers={"Content-Type":"application/json"}), timeout=60).read().decode())' "$uri"
for i in $(seq 1 60); do docker ps -q -f name=esp-wake-link | grep -q . || break; sleep 1; done
python3 - "$T" "$D/device.env" <<'PY'
import json, sys
t, out = sys.argv[1], sys.argv[2]
acc = json.load(open(f"{t}/data/accounts.json"))["accounts"][0]
dev = json.load(open(f"{t}/data/{acc['path']}"))
open(out, "w").write(f"SIGNAL_ACI={acc['uuid']}\nSIGNAL_DEVICE_ID={dev['deviceId']}\nSIGNAL_DEVICE_PASSWORD={dev['password']}\n")
print("device.env written, device id", dev["deviceId"])
PY
rm -rf "$T"
