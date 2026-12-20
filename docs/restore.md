# Restore after a failure

Two situations:

- **Same owner, machine lost or disk dead**: restore data from the backup, then reinstall the
  components on top. The bot keeps its Signal identity, memories, archive and smart-home setup.
- **New owner (a friend)**: there is no backup to restore. Follow the install order in `AGENTS.md`;
  every component README covers a fresh install.

## What you need from the owner

Only the owner has these; never ask for them in chat, let them type them on the machine:

1. The **restic repository password** (stored in their password manager).
2. Their **Apple ID login** for iCloud Drive (rclone remote), typed in `components/backup/icloud-login.sh`.
3. Access to the **bot's phone number** only if the Signal identity was not backed up (re-registration).

## Order

1. **Host**: install Ubuntu 24.04, the NVIDIA driver, Docker + compose plugin, then follow
   `components/host` (headless default, linger, DNS).
2. **Backup tooling**: build the backup image and log in to iCloud (`components/backup`, Install).
3. **Restore data**: `components/backup`, section "Restore everything". This brings back `~/.hermes`,
   the service folders with their `.env` / `secrets.env` files, signal-cli data, Home Assistant config,
   and the database dumps (Hindsight, Paperless).
4. **Models** (not in the backup, ~35 GB): `components/inference-ninfer` (`download.sh`, checks sha256)
   and `components/embeddings` (convert or download the GGUF).
5. **Start services in install order** (`AGENTS.md`): each `docker compose up -d` in its folder.
   Import the database dumps where the backup README says so (Hindsight Postgres, Paperless).
6. **Hermes plugin dependencies**: `docker exec -u hermes hermes hermes pm install`, then restart Hermes.
   The qwen_pick hook re-adds itself at container start (`components/memory-hindsight`).
7. **User services and timers** (`systemctl --user`): Qwen4 watchdog, backup timer, Claude relay.
   Root-level pieces (Thread route fix for Home Assistant) need `sudo` from the owner.
8. **Verify**: the checklist at the end of `AGENTS.md`, then each component's Verify section.

## Things that are easy to forget

- Hermes `model.context_length` must match the inference server (262144 with ninfer-all).
- signal-cli versions get cut off by Signal after a while: update the image if messages stop arriving.
- After restoring Hindsight, embeddings must come from the same embedding model (harrier-oss-v1-0.6b);
  otherwise re-embed (`components/memory-hindsight`, Gotchas).
- Home Assistant thermostats over Thread need the route fix on the host (`components/home-assistant`).
