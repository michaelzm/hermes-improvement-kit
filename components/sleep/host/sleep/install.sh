#!/bin/sh
# Install the root part of the sleep controller. Run: sudo sh ~/sleep/install.sh
#  - /usr/local/sbin/hermes-sleep (root-owned copy of ~/sleep/hermes-sleep)
#  - /etc/sudoers.d/hermes-sleep: the owner may run exactly that helper without a password
set -e
[ "$(id -u)" -eq 0 ] || { echo "Bitte mit sudo starten: sudo sh $0"; exit 1; }
D=$(dirname "$(readlink -f "$0")")
U=${SUDO_USER:?run with sudo from your own account}
install -o root -g root -m 755 "$D/hermes-sleep" /usr/local/sbin/hermes-sleep
printf '%s ALL=(root) NOPASSWD: /usr/local/sbin/hermes-sleep\n' "$U" > /etc/sudoers.d/hermes-sleep.tmp # privacy-ok: sudoers rule, no secret
chmod 440 /etc/sudoers.d/hermes-sleep.tmp
visudo -cf /etc/sudoers.d/hermes-sleep.tmp >/dev/null
mv /etc/sudoers.d/hermes-sleep.tmp /etc/sudoers.d/hermes-sleep
dev=$(ip route show default | awk '{print $5; exit}')
echo "Wake-on-LAN on $dev:"; ethtool "$dev" 2>/dev/null | grep -i 'wake-on' || true
echo "OK: hermes-sleep installed for $U"
