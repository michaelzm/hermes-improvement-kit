#!/bin/sh
# Thread border routers (Apple TV) only answer traffic whose source is in their own on-link ULA prefix, but Linux
# picks some other source (e.g. the FritzBox ULA). For every RA route via a non-default router (the Thread network),
# add a copy (metric 50) with a source address from the border router's ULA prefix; drop copies whose RA route is gone.
#
# Source choice (v2, 2026-12-15): the on-link ULA prefix (fd..) that is NOT also announced by the default router,
# and in it the stable address (not a rotating privacy "temporary" one). v1 took "the first deprecated fd address",
# which broke when a FritzBox privacy address became deprecated overnight (all thermostats unreachable).
# Runs from a systemd timer. DRYRUN=1 only prints the decision.
IF="${THREAD_IF:-<LAN_INTERFACE>}"   # the host NIC on the same LAN as the Thread border router
DEFGW=$(ip -6 route show default dev $IF | awk '/via/ {print $3; exit}')
GW_ULAS=$(ip -6 route show dev $IF | awk -v gw="$DEFGW" '$1 ~ /^fd/ && $2=="via" && $3==gw {print $1}')
SRC=""
for P in $(ip -6 route show dev $IF proto ra | awk '$1 ~ /^fd/ && $2 != "via" {print $1}'); do
  echo "$GW_ULAS" | grep -qx "$P" && continue
  PFX=$(echo "$P" | sed 's#::/64##; s#/64##')
  # stable address first (no "temporary"), then any address in that prefix
  SRC=$(ip -6 addr show dev $IF scope global | awk -v p="$PFX:" '/inet6 fd/ && index($2,p)==1 && !/temporary/ {sub("/.*","",$2); print $2; exit}')
  [ -n "$SRC" ] || SRC=$(ip -6 addr show dev $IF scope global | awk -v p="$PFX:" '/inet6 fd/ && index($2,p)==1 {sub("/.*","",$2); print $2; exit}')
  [ -n "$SRC" ] && break
done
[ -n "$SRC" ] || { echo "no Thread ULA source found, routes left unchanged"; exit 0; }
WANT=$(ip -6 route show dev $IF proto ra | awk -v gw="$DEFGW" '$2=="via" && $3!=gw && $1!="default" && $1 !~ /^fd/ {print $1" "$3}')
if [ -n "$DRYRUN" ]; then echo "src=$SRC"; echo "$WANT" | sed 's/^/route /'; exit 0; fi
echo "$WANT" | while read -r P G; do
  [ -n "$P" ] && ip -6 route replace "$P" via "$G" dev $IF src "$SRC" metric 50 proto static
done
ip -6 route show dev $IF proto static metric 50 | awk '{print $1}' | while read -r P; do
  echo "$WANT" | grep -q "^$P " || ip -6 route del "$P" dev $IF proto static metric 50
done
