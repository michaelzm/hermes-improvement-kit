#!/bin/sh
# Hue (re)link helper: after starting the Hue config flow in HA (Settings > Devices > Add > Philips Hue), pass its flow
# id. Retries the link step every 4 s for 10 min; succeeds once the bridge button has been pressed.
#   sh hue_link_wait.sh <flow_id>      (flow id: ./ha.sh '[{"type":"config_entries/flow/progress"}]')
T=$(grep ^HA_SETUP_TOKEN= "$HOME/homeassistant/secrets.env" | cut -d= -f2)
F="${1:?usage: hue_link_wait.sh <flow_id>}"
for i in $(seq 1 150); do
  r=$(curl -s -X POST "http://localhost:8123/api/config/config_entries/flow/$F" -H "Authorization: Bearer $T" -H "Content-Type: application/json" -d '{}')
  case "$r" in *create_entry*) echo "HUE LINKED after $((i*4)) s"; exit 0;; *"Unknown flow"*|*not_found*) echo "flow gone: $r"; exit 1;; esac
  sleep 4
done
echo "timeout, last: $(echo "$r" | head -c 200)"; exit 1
