#!/bin/sh
# Install the Thread route fix (run with: sudo sh $HOME/homeassistant/thread-route/install.sh)
set -e
D=$(dirname "$(readlink -f "$0")")
install -m 755 "$D/thread-route-fix.sh" /usr/local/sbin/thread-route-fix.sh
install -m 644 "$D/thread-route-fix.service" "$D/thread-route-fix.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now thread-route-fix.timer
systemctl start thread-route-fix.service
echo "OK: thread-route-fix installed"
