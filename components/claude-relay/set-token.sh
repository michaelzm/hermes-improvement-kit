#!/bin/sh
# Stores the long-lived Claude Code token for the Signal relay (from: claude setup-token). The token is not echoed.
set -e
D=$(dirname "$(readlink -f "$0")")
printf 'Token von "claude setup-token" einfügen (wird nicht angezeigt): '
stty -echo; read -r T; stty echo; echo
[ ${#T} -gt 20 ] || { echo "Das sieht nicht nach einem Token aus."; exit 1; }
umask 077; printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" > "$D/secrets.env"
systemctl --user restart claude-relay.service
echo "OK: Token gespeichert, Relay neu gestartet. In Signal: /claudean"
