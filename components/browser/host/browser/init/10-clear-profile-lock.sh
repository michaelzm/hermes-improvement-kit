#!/bin/sh
# A recreated container leaves Chromium's profile lock behind; Chromium then thinks another computer uses the profile.
rm -f /config/hermes-profile/SingletonLock /config/hermes-profile/SingletonCookie /config/hermes-profile/SingletonSocket
