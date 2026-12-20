# Backup

> Nightly encrypted backup of everything the Hermes setup needs to come back (configs, secrets, agent data,
> memory, archive, smart-home config) to iCloud Drive with restic over rclone, a chat watchdog, and the
> step-by-step restore of the whole machine.

## Why
- One machine holds the agent's memory (Hindsight), its chat history (`state.db`), the Paperless archive, the
  Signal registration, all service configs and their secrets. A disk failure must not lose any of it.
- restic gives deduplicated, encrypted, versioned snapshots; rclone's `iclouddrive` backend lets it use the iCloud
  storage the owner already pays for (no extra cloud account). Everything is encrypted before it leaves the box.
- Databases are not copied as live files: Paperless via its own exporter, Hindsight via `pg_dump`, Hermes'
  SQLite via the online backup API. Models and caches are excluded (re-downloadable, large).
- The owner sees problems without looking: a no-agent Hermes cron job posts to Signal only when the last run failed
  or is older than 36 h, with the likely fix (an expired iCloud login is the common case).

## Depends on
- Docker on the host; `loginctl enable-linger <user>` (user timers run headless, see `host`).
- An iCloud account with iCloud Drive and enough space (the reference setup uses the 200 GB plan), and the iPhone
  setting "Access iCloud Data on the Web" switched on.
- Optional but expected: `hermes-core` (watchdog), `memory-hindsight`, `archive-paperless` (their dumps are taken
  only if their containers exist).

## Files
| Repo path | Install to | Notes |
|---|---|---|
| `host/Dockerfile` | `$HOME/backup/Dockerfile` | image `hermes-backup`: rclone + restic |
| `host/backup.sh` | `$HOME/backup/backup.sh` | dumps, `restic backup`, retention, monthly check, status file |
| `host/excludes.txt` | `$HOME/backup/excludes.txt` | caches, models, live DB files |
| `host/icloud-login.sh` | `$HOME/backup/icloud-login.sh` | the owner logs rclone into iCloud (Apple ID + 2FA typed by them) |
| `host/secrets.env.example` | `$HOME/backup/secrets.env` (600) | `RESTIC_PASSWORD`, `RESTIC_REPOSITORY` |
| `host/systemd/hermes-backup.{service,timer}` | `~/.config/systemd/user/` | nightly 03:30, `Persistent=true` |
| `hermes/scripts/backup_watch.py` | `~/.hermes/scripts/backup_watch.py` | cron watchdog (no agent) |
| (created at runtime) | `$HOME/backup/rclone/rclone.conf` | iCloud session; secret, never commit |

## Install
1. Files and image:
   ```bash
   mkdir -p $HOME/backup && cp host/Dockerfile host/backup.sh host/excludes.txt host/icloud-login.sh $HOME/backup/
   cd $HOME/backup && chmod +x backup.sh icloud-login.sh && docker build -t hermes-backup .
   ```
2. Repository password: the owner generates a long random password, stores it in their password manager FIRST,
   then writes it into `$HOME/backup/secrets.env` (from `secrets.env.example`, `chmod 600`). An agent must not
   invent and keep it alone: without it the backup is unreadable.
3. iCloud login, typed by the owner (never in a chat): `sh $HOME/backup/icloud-login.sh` (asks Apple ID, password,
   2FA code; creates the rclone remote `icloud`).
4. First run by hand, then the timer:
   ```bash
   $HOME/backup/backup.sh            # ends with "OK <snapshot-id> <bytes>"
   mkdir -p ~/.config/systemd/user && cp host/systemd/hermes-backup.* ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now hermes-backup.timer
   ```
5. Watchdog (posts to Signal only on failure / stale):
   ```bash
   cp hermes/scripts/backup_watch.py ~/.hermes/scripts/
   docker exec -u hermes hermes hermes cron create "30 9 * * *" --name "Backup-Wächter" \
     --script backup_watch.py --no-agent --deliver signal --no-wrap-response
   ```

## Configuration
- Secrets (names only): `RESTIC_PASSWORD` (the only key to the backup; keep it in a password manager),
  `RESTIC_REPOSITORY` (default `rclone:icloud:Backups/hermes-restic`), and the rclone iCloud session in
  `$HOME/backup/rclone/rclone.conf`. The Apple ID and its password are never stored by the agent.
- What is backed up (relative to `$HOME`, each only if it exists): `.hermes` (config, `.env`, SOUL, memories, skills,
  plugins, cron, workspace), the compose folders of every component (`hermes`, `signal` incl. the signal-cli
  registration, `mail`, `freigabe`, `browser` profile with logins, `tts`, `recall`, `hindsight`, `homeassistant`
  incl. the Matter fabric, `archivki`, `ninfer-all`, `searxng`, `desktop`, `backup`), `paperless/export` +
  compose + secrets, `HyperQwen/local` (rollback configs), `~/.config/systemd/user`, Claude Code memory notes, plus the
  dumps in `$HOME/backup/dumps` (`hindsight.dump`, `hermes-state.db`). Secrets files are included on purpose (they
  are encrypted by restic); that is what makes a full restore possible.
- Retention: 7 daily, 4 weekly, 12 monthly; on the 1st of each month `restic check --read-data-subset=10%`.
- `BACKUP_HOST` (env, default `hostname -s`) is the restic host tag; keep it the same after a reinstall so
  `forget` keeps pruning the old snapshots.
- Size on the reference machine: about 0.5-1 GB raw before deduplication (Hermes data ~240 MB, browser profile
  ~290 MB, Paperless export ~70 MB, dumps ~57 MB); models (~35 GB) are excluded.

## Verify
```bash
systemctl --user list-timers hermes-backup.timer --no-pager      # next run 03:30
cat ~/.hermes/workspace/backup-status.json                        # {"ok": true, "step": "done", ...}
tail -3 $HOME/backup/last-run.log                                 # "OK <id> <bytes>"
cd $HOME/backup && docker run --rm --env-file secrets.env -v $PWD/rclone:/config/rclone hermes-backup restic snapshots
docker exec -u hermes hermes hermes cron list | grep -i backup     # watchdog job present
```
Do a test restore of one file once (below, step 4 with `--include /src/hermes/compose.yaml`): a backup that was
never restored is not proven.

## Restore everything from backup (new or wiped machine)
Order matters: secrets and data first, then models, then services. Run as the normal user unless `sudo` is shown.
1. **Base system** as in `components/host` (Ubuntu, NVIDIA driver, Docker, user in the `docker` group,
   `sudo loginctl enable-linger $USER`). Clone this kit.
2. **Backup tool**: copy `components/backup/host/*` to `$HOME/backup`, `docker build -t hermes-backup .`.
   The owner writes `secrets.env` (`RESTIC_PASSWORD` from the password manager, `RESTIC_REPOSITORY`) and runs
   `sh $HOME/backup/icloud-login.sh`.
3. **Pick a snapshot**:
   ```bash
   cd $HOME/backup
   R() { docker run --rm -i --env-file secrets.env -v $PWD/rclone:/config/rclone -v $HOME/restore:/restore hermes-backup restic "$@"; }
   R snapshots                      # newest first is "latest"
   ```
4. **Restore into a staging folder** (never straight over a live `$HOME`):
   ```bash
   mkdir -p $HOME/restore && R restore latest --target /restore
   ls $HOME/restore/src             # the backed-up folders, as they were under $HOME
   sudo chown -R $USER:$USER $HOME/restore
   rsync -a $HOME/restore/src/ $HOME/          # puts .hermes, hermes, signal, paperless/export, ... back
   ```
5. **Hermes chat history**: the live `state.db` is not in the snapshot; the consistent copy is:
   `cp $HOME/backup/dumps/hermes-state.db $HOME/.hermes/state.db` (Hermes stopped).
6. **Models** (excluded from the backup): follow the Install sections of `inference-ninfer` (download script,
   checksums), `embeddings` (build the GGUF), `tts` (prepare the model). Hermes plugin dependencies:
   `docker exec -u hermes hermes hermes pm install` after Hermes is up.
7. **Hindsight memory**:
   ```bash
   cd $HOME/hindsight && docker compose up -d db && sleep 10        # service "db" = container hindsight-db
   docker exec -i hindsight-db pg_restore -U hindsight -d hindsight --clean --if-exists < $HOME/backup/dumps/hindsight.dump
   docker compose up -d
   ```
   Embeddings are inside the dump; no re-embedding as long as the same embedding model is served.
8. **Paperless**: `cd $HOME/paperless && docker compose up -d`, then
   `docker exec -u paperless paperless document_importer /usr/src/paperless/export` (the export was restored into
   `$HOME/paperless/export`). Users, tags, workflows and documents come back from the export.
9. **Start the rest** in the kit's install order (`AGENTS.md`): `cd $HOME/<component> && docker compose up -d` for
   inference, embeddings, signal, hermes, tts, freigabe, mail, browser, archivki, homeassistant.
   Signal keeps working because `signal/data` (the registration) was restored; do not re-register the number.
10. **User timers and root-level pieces** (not in `$HOME`, so not in the backup; the owner runs the sudo lines):
    `systemctl --user daemon-reload && systemctl --user enable --now hermes-backup.timer` plus the other timers in
    `~/.config/systemd/user` (watchdog, relay); `sudo sh $HOME/homeassistant/thread-route/install.sh`; host fixes
    from `components/host` (DNS, headless target).
11. **Verify** with the checklist in `AGENTS.md` ("Verify the whole setup") and send the bot a Signal message.
    Then delete `$HOME/restore`.

## Rollback
- Stop: `systemctl --user disable --now hermes-backup.timer`; remove the watchdog with
  `hermes cron list` / `hermes cron remove <id>`.
- The repository in iCloud stays readable with the password; delete it only on the owner's explicit request
  (iCloud Drive folder `Backups/hermes-restic`).

## Gotchas
- **The restic password is the single point of failure**: lose it and the backup is noise. Owner's password manager,
  before the first run.
- **iCloud sessions expire** (rclone iclouddrive uses a web session with 2FA trust). Symptom: run fails at
  `repo-init`/`backup` with 401/421/"trust" errors; the watchdog then says to re-run `icloud-login.sh`. Only the
  owner can do that (Apple ID + 2FA). "Access iCloud Data on the Web" must be on, or login fails.
- **On the reference machine the first full run is still pending**: the last run stopped at `repo-init` because the
  owner had not yet done the iCloud login (no `[icloud]` remote). The watchdog reported it as designed. Treat this
  component as reviewed-but-not-yet-proven until a snapshot and a test restore exist.
- **Do not back up live databases as files**: a copied Postgres data dir or an open SQLite with WAL can be
  inconsistent. That is why `state.db*` is excluded, Paperless `pgdata/` and Hindsight's Postgres volume (`hindsight-pg`) are
  not in the path list, and all three are dumped/exported instead.
- **Installed-but-stopped containers fail the run on purpose**: a dump step runs when its container exists; if it is
  stopped the export fails and the watchdog reports it, instead of silently skipping the archive.
- **Things outside `$HOME` are not covered**: `/etc` changes, `/usr/local/sbin/thread-route-fix.sh`, system
  units. They are reproducible from this kit (`host`, `home-assistant`), which is why the kit itself is part of the
  disaster plan.
- `restic` caches index data in `$HOME/backup/cache` (excluded); the first run after a restore re-downloads it.
