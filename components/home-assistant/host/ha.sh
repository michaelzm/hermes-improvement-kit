#!/bin/sh
# Wrapper: run ha_ws.py inside the Home Assistant image (has aiohttp), host network.
exec docker run --rm --network host -v "$HOME/homeassistant:/w:ro" --entrypoint python3 ghcr.io/home-assistant/home-assistant:stable -I /w/ha_ws.py "$1"
