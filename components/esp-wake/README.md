# ESP32 wake listener

> An ESP32 on the LAN listens for Signal messages to the assistant and wakes the sleeping box (Wake-on-LAN) within
> seconds, so `components/sleep` can poll rarely and still answer fast.

## Why
With `components/sleep` the box is suspended most of the time and wakes on a timer (5 min day / 30 min night) to read
Signal. Nothing on the LAN can see a Signal message arrive; except a **linked Signal device**. Signal delivers every
envelope to each device of the account separately, so a microcontroller registered as a linked device of the
assistant's account gets its own (end-to-end encrypted) copy. It has no keys and never decrypts: the cleartext envelope
metadata says enough. Envelope field `urgent` is true for real messages and typing, false for receipts and sync; field
19 (`source_service_id_binary`) identifies copies of the assistant's own outgoing messages. Urgent + not own → WoL.

Measured on the reference box: box awake 4 s after the message, answer after ~75 s (48 s model load from a SATA SSD).
With the ESP healthy `sleepd` polls only as a fallback (15 min day / 60 min night).

## Depends on
`sleep` (and therefore `signal`, `inference-ninfer`), a working Wake-on-LAN on the box (test: `sleepctl test 600`, then
send a magic packet), an **ESP32** dev board (classic ESP32 is fine; 4 MB flash), Docker for the ESP-IDF build image
(`espressif/idf:v5.3.2`, ~5 GB). Optional: 0.96" SSD1306 OLED (I2C).

Not an ESP8266: see Gotchas (TLS) — it was tried.

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `fw/` | `~/esp-wake/fw/` | ESP-IDF 5.3 project: `main/main.c` (Wi-Fi, TLS, websocket, protobuf, WoL, HTTP), `main/display.c` (OLED) |
| `fw/gen_secrets.py` | `~/esp-wake/fw/` | writes `main/secrets.h` (mode 600, gitignored) from the two env files + this box's NIC (MAC, IP, broadcast) |
| `fw/main/signal-ca.pem` | (built in) | Signal's own root CA, from signalapp/libsignal `rust/net/res/signal.cer`; pinned |
| `link.sh` | `~/esp-wake/` | links device "esp-wake" via the running signal-cli daemon, keeps only its login in `device.env` |
| `proto.py` | `~/esp-wake/` | PC prototype of the same protocol; prints envelope metadata (`python3 proto.py 60`) |
| `wifi.env.example`, `device.env.example` | `~/esp-wake/wifi.env`, `device.env` (600) | secrets |

## Install
1. `mkdir -p ~/esp-wake && cp -r components/esp-wake/* ~/esp-wake/ && chmod 700 ~/esp-wake`
2. `cp ~/esp-wake/wifi.env.example ~/esp-wake/wifi.env && chmod 600 ~/esp-wake/wifi.env`, the owner fills in the Wi-Fi.
3. Ask the owner (it adds a device to the assistant's Signal account), then `sh ~/esp-wake/link.sh`.
   Check: `python3 ~/esp-wake/proto.py 20` prints `101 Switching Protocols`.
4. `cd ~/esp-wake/fw && python3 gen_secrets.py` (`WAKE_NIC=<iface>` if the default route isn't the wake NIC).
5. Build and flash (board on USB, here `/dev/ttyUSB0`):
   ```bash
   docker run --rm -u $(id -u):$(id -g) -e HOME=/tmp -v ~/esp-wake/fw:/project -w /project espressif/idf:v5.3.2 idf.py set-target esp32 build
   docker run --rm -u $(id -u):$(id -g) --group-add $(stat -c %g /dev/ttyUSB0) --device /dev/ttyUSB0 -e HOME=/tmp \
     -v ~/esp-wake/fw:/project -w /project espressif/idf:v5.3.2 idf.py -p /dev/ttyUSB0 -b 460800 flash
   ```
6. In `~/sleep/config.json`: `"esp_url": "http://esp-wake.<LAN_DOMAIN>/status"`, restart `hermes-sleepd`.
7. Power the ESP from a USB charger, not from the box (its USB ports may be unpowered while suspended).

## Configuration
`sleep` config: `esp_url`, `poll_day_esp_min` (15), `poll_night_esp_min` (60). Firmware constants: `main.c`
(`KEEPALIVE_S` 30, `DEAD_S` 95, `WOL_MIN_GAP_S` 20), `display.c` (`SDA` 21, `SCL` 22, `CONTRAST`, `NIGHT_FROM/TO`,
`DISPLAY_EVENT_S`). Hostname `esp-wake` (DHCP). OLED wiring: VCC→3V3, GND→GND, SCL→GPIO22, SDA→GPIO21.

## Verify
```bash
curl http://esp-wake.<LAN_DOMAIN>/status   # "connected":true, "last_rx_s" < 60, "last_error":""
sleepctl                                   # "ESP wake listener: connected to Signal ..."; poll says "fallback poll"
sleepctl test 900                          # then send the assistant a Signal message: box back within seconds,
sleepctl history                           # entry marked "(Signal message via ESP)"
```
Serial log after a reset: `OLED at 0x3c`, `wifi up`, `TLS ok: TLS-ECDHE-RSA-...`, `connected to Signal as linked device`.

## Rollback
Set `"esp_url": ""` in `~/sleep/config.json` (back to 5/30 min polling) and unplug the ESP. Remove the Signal device:
JSON-RPC `removeDevice {"deviceId": N}` on signal-cli (`listDevices` shows N).

## Gotchas
- **Signal's server picks an Ed25519 certificate whenever the client offers ECDSA** and then aborts the handshake
  ("internal error"); embedded TLS stacks can't verify Ed25519. The firmware offers only RSA PKCS#1 signature algorithms
  and ECDHE-RSA suites (`mbedtls_ssl_conf_sig_algs`, mbedTLS 3 = ESP-IDF 5), TLS 1.2. The ESP8266's BearSSL always
  offers ECDSA and has ~40 KB RAM left; Arduino-ESP32 2.x (mbedTLS 2.28) can't drop ECDSA either.
- Server cert chain does not include the root (`openssl s_client` says "unable to verify the first certificate");
  verify against `signal-ca.pem`.
- Websocket auth: `Authorization: Basic base64("<ACI>.<deviceId>:<password>")` on `GET /v1/websocket/`; keepalive
  `GET /v1/keepalive` every 30 s; every `PUT /api/v1/message` must be answered 200 or it is redelivered.
- The link step creates a full signal-cli data dir with the **account's master keys**; `link.sh` deletes it and keeps
  only the device login.
- `proto.py` and the ESP log in as the same device: don't leave both running.
- If Signal changes the device protocol, the ESP stops waking the box; the timer fallback still works.
- `/wake` (manual WoL) has no auth: anyone on the LAN can wake the box, nothing more.
- OLED burn-in: low contrast, content shifted every minute, dark at night unless something happened in the last 5 min.
