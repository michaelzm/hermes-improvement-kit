# Placeholders

Files in this repo never contain personal data or secrets. Personal values are written as
`<PLACEHOLDER>`; secrets live in `.env` files that you create from the `*.env.example` next to them.

Find every placeholder that still needs a value:

```bash
grep -rnoE '<[A-Z][A-Z0-9_]+>' components docs | sort -u
```

| Placeholder | Meaning | Example |
|---|---|---|
| `<OWNER_NAME>` | First name of the person the assistant works for (used in prompts) | `Alex` |
| `<OWNER_FULL_NAMES>` | Full names that appear as *recipients* on the owner's letters (archive filing) | `Alex Example, Sam Example` |
| `<ASSISTANT_NAME>` | Persona name of the Hermes agent | `Nemo` |
| `<OWNER_SIGNAL_NUMBER>` | Owner's phone number in E.164, the only allowed Signal sender | `+491700000001` | <!-- privacy-ok: fake example -->
| `<BOT_SIGNAL_NUMBER>` | The assistant's own Signal number (registered in signal-cli) | `+491700000002` | <!-- privacy-ok: fake example -->
| `<HOST>` | LAN hostname of the machine | `myserver.local` |
| `<LAN_GATEWAY_IP>` | Router IP (DNS fallback for containers) | `192.168.1.1` | <!-- privacy-ok: fake example -->
| `<BOT_MAILBOX>` | Mail address of the assistant's own mailbox | `assistant@example.com` |
| `<TIMEZONE>` | IANA timezone | `Europe/Berlin` |

User-facing texts (Signal notices, approval cards) are German. Translate them in place if needed.
| `<OWNER_FULL_NAME>` | Owner's full name (email signature, sender name) | `Alex Example` |
| `<PICKUP_MARKET>` | Grocery pickup market: name, address, market number | `REWE Example, Main St 1, market 123456` |
| `<POSTCODE>` | Postcode used to choose the market | `80331` |
| `<GROCERY_BUDGET>` | Weekly grocery budget | `60 EUR` |
| `<LAN_INTERFACE>` | Host network interface (Home Assistant Matter, Thread route fix) | `enp3s0` |
| `<BROWSER_VIEWER_URL>` | URL the owner opens for the shared browser viewer | `https://localhost:3001` |
| `<SMS-CODE>`, `<PIN>` | Typed by the owner during Signal registration; never stored | |
| `<LAN_DOMAIN>` | Local DNS domain of the router (DHCP host names resolve as `<host>.<LAN_DOMAIN>`) | `fritz.box`, `lan` |
| `<WIFI_SSID>` / `<WIFI_PASSWORD>` | Wi-Fi the ESP32 wake listener joins (`components/esp-wake/wifi.env`, never committed) | — |
