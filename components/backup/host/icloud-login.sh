#!/bin/sh
# One-time (and whenever iCloud asks again): log rclone into iCloud Drive. The OWNER runs this and types Apple ID,
# password and the 2FA code themselves (never in a chat). Needs "Access iCloud Data on the Web" ON on the iPhone
# (Settings > Apple ID > iCloud). Run: sh $HOME/backup/icloud-login.sh
cd "$(dirname "$0")" && docker build -q -t hermes-backup . >/dev/null
mkdir -p rclone
if [ -f rclone/rclone.conf ] && grep -q '^\[icloud\]' rclone/rclone.conf; then
  exec docker run --rm -it -v "$PWD/rclone:/config/rclone" hermes-backup rclone config reconnect icloud:
fi
exec docker run --rm -it -v "$PWD/rclone:/config/rclone" hermes-backup rclone config create icloud iclouddrive --all
