# host

> The base the other components assume: a headless Ubuntu box with Docker and the NVIDIA runtime, user
> services that run without a login, working DNS for containers, and a private SearXNG for web search.

## Why
- **Headless by default.** A desktop session (Xorg/GNOME) holds GPU memory. Qwen4's startup peak (CUDA graph
  capture) needs more VRAM than steady state shows; with the desktop on, the previous server crash-looped 18 times
  at 23.05 GiB free and only started at 23.06. With the desktop off, initial free VRAM rose to 23.22 GiB and three
  restarts in a row worked first try. The desktop can still be started on demand.
- **Linger** keeps systemd *user* services and timers (Qwen4 watchdog, backup timer, optional Claude relay)
  running while nobody is logged in.
- **Container DNS**: Docker copies the host's `/etc/resolv.conf`. A dangling symlink (systemd-resolved disabled,
  e.g. after retiring Pi-hole) leaves compose networks without DNS.
- **SearXNG** gives Hermes web search without an API key or an account: your own instance asks the public search engines
  (they see the search words and the box's IP). It returns previews only; `web-evidence` turns them into answers.

## Depends on
- Ubuntu 24.04 (tested), Docker Engine + compose plugin, NVIDIA driver with CUDA 13 support (580 series tested) and
  `nvidia-container-toolkit`. Reference machine: Ryzen 7 5800X3D (16 threads), 31 GB RAM, RTX 3090 24 GB,
  240 GB SATA SSD for Linux.
- Root is needed for the steps marked `sudo`: the owner runs them (an agent usually has no sudo password).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `desktop/desktop-off.sh` | `$HOME/desktop/` | `sudo sh ~/desktop/desktop-off.sh`: boot to multi-user.target, stop the display manager now |
| `desktop/desktop-on.sh` | `$HOME/desktop/` | `sudo sh ~/desktop/desktop-on.sh` until next reboot, `--immer` = permanently |
| `searxng/compose.yaml` | `$HOME/searxng/compose.yaml` | container `searxng`, ports 127.0.0.1/172.17.0.1:8888 |
| `searxng/config/settings.yml.example` | `$HOME/searxng/config/settings.yml` | limiter off, JSON output on; set `secret_key` |

## Install
```bash
# run from this folder (components/host)
# Docker + NVIDIA runtime (see docs.docker.com and NVIDIA's container toolkit guide), then:
docker run --rm --gpus all ubuntu nvidia-smi                 # must list the GPU

# headless by default (owner runs it)
mkdir -p ~/desktop && cp desktop/*.sh ~/desktop/
sudo sh ~/desktop/desktop-off.sh

# user services without login (owner runs it)
sudo loginctl enable-linger "$USER"

# container DNS: only if /etc/resolv.conf is a dangling symlink or points at a resolver containers cannot reach
ls -l /etc/resolv.conf && cat /etc/resolv.conf
#   fix (owner runs it): sudo rm /etc/resolv.conf && printf 'nameserver <LAN_GATEWAY_IP>\nnameserver 1.1.1.1\n' | sudo tee /etc/resolv.conf

# SearXNG
mkdir -p ~/searxng/config && cp searxng/compose.yaml ~/searxng/ && cp searxng/config/settings.yml.example ~/searxng/config/settings.yml
sed -i "s/CHANGE_ME/$(openssl rand -hex 32)/" ~/searxng/config/settings.yml
cd ~/searxng && docker compose up -d
```
Hermes side (`components/hermes-core`): `web.search_backend: searxng` and `SEARXNG_URL=http://host.docker.internal:8888`
in `~/.hermes/.env` (not a secret).

## Configuration
- Desktop on for a session: `sudo sh ~/desktop/desktop-on.sh`; back to headless: `sudo sh ~/desktop/desktop-off.sh`.
  **Do not (re)start Qwen4 while the desktop runs.**
- Port pattern used by every service in this kit: `127.0.0.1:<port>` for the host and `172.17.0.1:<port>` (the
  docker0 gateway) for containers, which reach it as `host.docker.internal:<port>` (`extra_hosts:
  host.docker.internal:host-gateway`). Nothing is published to the LAN unless a component says so.
- Hermes' page extraction (`web.extract_backend`) has no local option of its own; `web-evidence` adds one. Without it, `exa`
  (keyless cloud) works: page addresses then leave the box.
- Suspend: `sudo rtcwake -m no -s <seconds> && sudo systemctl suspend` (wake by RTC works; containers and the
  locked n-gram table survive).
- Dual boot with Windows: Windows keeps the hardware clock in local time, Linux in UTC. After a Windows boot the
  Linux clock is off by 1-2 h until NTP syncs, which garbles log and container timestamps around boot. Fix on the
  Windows side: registry `HKLM\SYSTEM\CurrentControlSet\Control\TimeZoneInformation`, DWORD `RealTimeIsUniversal` = 1.
  Never touch the Windows disk from Linux.

## Verify
```bash
systemctl get-default                       # multi-user.target
loginctl show-user "$USER" -p Linger        # Linger=yes
nvidia-smi --query-gpu=memory.used,memory.total --format=csv   # before Qwen4: almost nothing used
docker run --rm alpine nslookup github.com  # resolves
curl -s 'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200   # JSON with "results"
docker exec hermes curl -s -o /dev/null -w '%{http_code}\n' 'http://host.docker.internal:8888/search?q=test&format=json'   # 200
systemctl --failed                          # nothing important
```

## Rollback
- Desktop back permanently: `sudo sh ~/desktop/desktop-on.sh --immer`.
- Linger off: `sudo loginctl disable-linger "$USER"` (user timers then stop at logout).
- SearXNG: `docker compose down` in `~/searxng`, then set another `web.search_backend` in Hermes.

## Gotchas
- **Startup VRAM, not steady state, decides** whether Qwen4 starts: steady-state free memory understates the peak
  by >0.3 GB. Keep the desktop off and nothing else on the GPU.
- **`rtcwake -m mem` fails** with the NVIDIA driver's `PreserveVideoMemoryAllocations=1`; suspend must go through
  `systemctl suspend` (nvidia-suspend.service).
- **Driver upgrades need a reboot**: after `apt full-upgrade` moved the NVIDIA driver, the GPU was unusable
  ("driver/library version mismatch") until reboot.
- **Interface and sensor names change** after kernel/hardware updates: `fancontrol` (needs `sudo pwmconfig`) and a
  `wol@<nic>` unit pointing at the old NIC name failed silently. Check `systemctl --failed` after upgrades.
- **Wake-on-LAN may not work** on some boards; a smart plug plus BIOS "power on after AC loss" is a simple fallback.
- **Home routers drop DNS lookups under load**: with 20 new names at once, 58 of 120 lookups took more than 4 s here, because the
  resolver waits 5 s before it asks again. `options timeout:1 attempts:3` in `/etc/resolv.conf` (owner, sudo): 0 of 120, slowest 3 s,
  and local names keep working. Try it without root: `RES_OPTIONS="timeout:1 attempts:3" <command>`.
- **SearXNG returns 403 for `format=json`** unless `json` is listed in `search.formats`. The container chowns
  `config/` to its own user (uid 977); edit `settings.yml` with sudo or via `docker exec`.
- **Long sudo one-liners pasted into a terminal wrap and break**: give the owner short scripts to run.
- **The system SSD is small** (240 GB, ~33 GB of it models): check `df -h /` before large downloads.
