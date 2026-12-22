#!/bin/bash
# Restart the Qwen4 server when its engine is dead (e.g. CUDA OOM): the API process can keep running and the container
# stays "running"/"healthy", so Docker never restarts it on its own. Dead = a tiny completion answered with HTTP 5xx or
# a reset connection, or (vLLM/HyperQwen only) "EngineDeadError" in the log since the container started.
# A slow answer (busy) is NOT dead. At most 3 restarts per hour, then it gives up and reports.
# Run every 2 min by the systemd user timer qwen4-watchdog.timer. Each action writes one event to
# $HOME/.hermes/workspace/qwen4-watchdog.json, which the Hermes cron script qwen4_watch.py reports via Signal.
# Watches whichever Qwen4 server runs: ninfer-qwen4 (this kit) or qwen4-qwen4-1 (HyperQwen rollback).
# ninfer-all is probed directly on :8010 (behind the sleep controller's gate on :8000, whose requests count as activity).
C=qwen4-qwen4-1; P=8000; N=$(docker ps --format '{{.Names}}' | grep -xE 'ninfer-(qwen4|muse)' | head -1); [ -n "$N" ] && { C=$N; P=8010; }
HERE=$(dirname "$(readlink -f "$0")")
LOG="$HERE/qwen4-watchdog.log"; EV="$HOME/.hermes/workspace/qwen4-watchdog.json"
state=$(docker inspect -f '{{.State.Status}} {{.State.StartedAt}}' $C 2>/dev/null) || exit 0
set -- $state; [ "$1" = running ] || exit 0
# ninfer-all is loaded/unloaded on demand by the sleep controller (components/sleep): only judge it while the gate says
# "up" (a probe racing with an unload before suspend once restarted it), and re-check right before restarting.
gate_up() { [ "$C" = qwen4-qwen4-1 ] || curl -s -m 3 http://127.0.0.1:8000/gate/model | grep -q '"state": "up"' || ! curl -s -m 3 -o /dev/null http://127.0.0.1:8000/gate/model; }
gate_up || exit 0
started=$(date -d "$2" +%s); [ $(( $(date +%s) - started )) -lt 480 ] && exit 0   # still starting up (HyperQwen ~4 min)
dead=""
docker logs --since "$started" $C 2>&1 | grep -qE "EngineDeadError|EngineCore encountered an issue" && dead="EngineDeadError in log"
if [ -z "$dead" ]; then
  code=$(curl -s -m 120 -o /dev/null -w '%{http_code}' http://127.0.0.1:$P/v1/chat/completions -H 'Content-Type: application/json' \
    -d '{"max_tokens":1,"messages":[{"role":"user","content":"ok"}],"chat_template_kwargs":{"enable_thinking":false}}')
  case "$code" in 5*) dead="probe HTTP $code";; 000) curl -s -m 5 -o /dev/null http://127.0.0.1:$P/v1/models || dead="API not reachable";; esac
fi
[ -z "$dead" ] && exit 0
gate_up && [ "$(docker inspect -f '{{.State.Status}}' $C 2>/dev/null)" = running ] || exit 0   # unloaded meanwhile
recent=$(awk -v t=$(( $(date +%s) - 3600 )) '$1 > t && /restart/' "$LOG" 2>/dev/null | wc -l)
if [ "$recent" -ge 3 ]; then echo "$(date +%s) $(date '+%F %T') dead ($dead) but 3 restarts in the last hour - giving up" >> "$LOG"
  reason="gave_up"; else
  echo "$(date +%s) $(date '+%F %T') restart: $dead" >> "$LOG"; docker restart -t 20 $C >/dev/null 2>&1; reason="restarted"; fi
oom=$(docker logs --since "$started" $C 2>&1 | grep -c OutOfMemoryError)
mkdir -p "$(dirname "$EV")"
python3 -c 'import json,sys,time; json.dump({"epoch":int(time.time()),"time":time.strftime("%Y-%m-%d %H:%M"),"action":sys.argv[1],"why":sys.argv[2],"oom":int(sys.argv[3]),"container":sys.argv[5]},open(sys.argv[4],"w"))' "$reason" "$dead" "$oom" "$EV" "$C"
