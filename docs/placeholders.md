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
| `<OWNER_SIGNAL_NUMBER>` | Owner's phone number in E.164, the only allowed Signal sender | `+491701234567` |
| `<BOT_SIGNAL_NUMBER>` | The assistant's own Signal number (registered in signal-cli) | `+491707654321` |
| `<HOST>` | LAN hostname of the machine | `aimachine.local` |
| `<LAN_GATEWAY_IP>` | Router IP (DNS fallback for containers) | `192.168.1.1` |
| `<BOT_MAILBOX>` | Mail address of the assistant's own mailbox | `assistant@example.com` |
| `<TIMEZONE>` | IANA timezone | `Europe/Berlin` |

User-facing texts (Signal notices, approval cards) are German. Translate them in place if needed.
