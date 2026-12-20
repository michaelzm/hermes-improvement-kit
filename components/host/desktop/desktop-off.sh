#!/bin/sh
# Headless by default: boot without the desktop (GDM), stop it now.
# Frees the GPU memory Xorg/gnome-shell hold, so Qwen4 starts reliably.
# Run: sudo sh $HOME/desktop/desktop-off.sh   (install to ~/desktop/)
set -e
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo starten"; exit 1; }
systemctl set-default multi-user.target
systemctl stop display-manager.service || true
echo "Desktop aus (auch nach Neustart). Wieder an: sudo sh ~/desktop/desktop-on.sh"
