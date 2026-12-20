#!/bin/sh
# Start the desktop (GDM) until the next reboot; boot default stays headless.
# Permanently back on:  sudo sh ~/desktop/desktop-on.sh --immer
# Note: while the desktop runs, Qwen4 must not be (re)started - its start needs that GPU memory.
set -e
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
if [ "$1" = "--immer" ]; then systemctl set-default graphical.target; fi
systemctl start display-manager.service
echo "Desktop an. Standard beim Booten: $(systemctl get-default)"
