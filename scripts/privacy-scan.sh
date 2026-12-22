#!/bin/sh
# Flags anything in the repo that looks personal or secret. Run before every commit:
#   sh scripts/privacy-scan.sh            (whole repo)      sh scripts/privacy-scan.sh components/mail
# A line that is a deliberate, reviewed exception can carry the marker  privacy-ok  (in a comment).
# Exit code 1 when something was found.
cd "$(dirname "$0")/.." || exit 2
target="${1:-.}"
patterns='
names|(Michael|Zemler|zemler|Gabriele|G(ü|ue)nther)
persona|\b(Nemo|Iris)\b
host|aimachine
phone|(\+|00)49[ /-]?1[5-7][0-9]|\b01[5-7][0-9][ /-]?[0-9]{6,}
email|[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z.]{2,}
places|(Ampfing|Campeon|Infineon|Neubiberg|Tegernseer|Obergiesing|Fasangarten|Berg am Laim|440491)
errands|(Pneuhage|Nabholz|\bHaas\b|Smart Repair|Rimprofi|Wheel Performance|Audi|\bS4\b|hkk|Osteopath|M-AB ?[0-9])
network|(192\.168\.[0-9]+\.[0-9]+|\bfd[0-9a-f]{2}:[0-9a-f]{1,4}:|fe80::[0-9a-f])
pairing|\b[0-9]{4}-[0-9]{3}-[0-9]{4}\b|\bMT:[0-9A-Z.-]{10,}
secret|(eyJ[A-Za-z0-9_-]{10,}|\bsk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|xox[bp]-|-----BEGIN [A-Z ]*PRIVATE KEY)
assign|((TOKEN|KEY|SECRET|PASSWORD|PASS)[A-Z_]*[ ]*[:=][ ]*["'"'"']?[A-Za-z0-9+/_.-]{12,})
'
found=0
echo "$patterns" | while IFS='|' read -r label rx; do
    [ -z "$label" ] && continue
    grep -rnIE --exclude-dir=.git --exclude=privacy-scan.sh -e "$rx" "$target" 2>/dev/null \
        | grep -v 'privacy-ok' | grep -vE 'noreply@anthropic\.com|@example\.(com|org)' \
        | { if [ "$label" = email ]; then grep -vE '@[A-Za-z0-9.-]+\.example\b'; else cat; fi; } \
        | sed "s/^/[$label] /"
done | tee /tmp/privacy-scan.$$ 
if [ -s /tmp/privacy-scan.$$ ]; then found=1; fi
rm -f /tmp/privacy-scan.$$
[ "$found" = 0 ] && echo "privacy scan: clean"
exit $found
