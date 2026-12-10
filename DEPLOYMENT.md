# VM deployment

The checkout lives at `/home/deploy/dvoretskii`. SSH access: `ssh bot`.

This VM uses `compose.yaml`, which Docker Compose selects by default. The
original `docker-compose.*.yml` files describe the old environments.

```sh
cd /home/deploy/dvoretskii
sudo docker compose up -d --build
sudo docker compose ps
sudo docker compose logs --tail=100 bot
sudo docker compose restart bot
sudo docker compose down
```

The bot, local Telegram Bot API, renderer, VictoriaMetrics, FlareSolverr,
and Caddy run in Docker.
Caddy serves the built Mini App and proxies its API to the bot. Ports 80/443
are public; metrics and application ports stay on the Docker network.
The domain from `.env` must point to this VM for HTTPS certificates to work.

The bot and renderer run as UID/GID 1000, matching the `deploy` account.
Configuration is in `.env`; Google credentials are mounted from `gkeys.json`.
Neither file is included in the image or Git. Application state lives in `data/`
and `state/`. On the first Compose startup the bot reads the old root `db.json`
through a read-only mount. It writes the active pair into the existing data
volume as `data/database/db.json` (users, settings, bills and reminders) and
`data/database/db2.json` (caches, message links, scheduled background jobs and
Telegram/TikTok delivery cursors). Chat preferences for crypto charts stay in
`db.json`. The links between posted chart cards and messages live in `db2.json`.
The old root file is a snapshot from before the split. For a fresh VM, create
the volume directory as the deploy user with `install -d -m 700 data/database`.
Direct Python launches reuse `data/database/` when present. Otherwise they split
the current directory's `db.json` in place. Override the directory with
`BOT_DATABASE_DIR`. To switch an already split local database to Compose, copy
the stopped database pair into `data/database/` before starting the container.

For a backup while the bot is running, an admin can use `/db` in the
designated chat. The bot sends `db.json` and `db2.json` together from the same
snapshot. For a filesystem backup or restore, stop the bot and copy the active
database directory, including any pending writes. The next startup completes
interrupted writes before loading the pair.

The bot connects to `http://telegram-api:8081`. This service runs with
`--local`, uses `TELEGRAM_API_ID`/`TELEGRAM_API_HASH`, and keeps its working
directory in `state/telegram-api`. Port 8081 is not published on the host.
Both services use UID/GID 1000. The bot mounts that directory read-only at
the same absolute path so Telegram's downloaded files are accessible.
The Python client sends uploads as multipart data rather than `file://`
references to temporary paths that exist only in the bot container.

When moving a bot from public Telegram Bot API to this local server for the
first time, prepare and check the local service, stop the polling bot, call
the public API's `logOut` once, then start the bot with the local endpoint.
Never print the token or run cloud `logOut` during routine local deployments.
After successful logout, cloud login is unavailable for 10 minutes.
See https://core.telegram.org/bots/api#logout.

The local API permits uploads up to 2000 MB. Application download limits
remain separate: yt-dlp currently has a 250 MiB limit. A larger source file
can still fail before a complete uploadable video is produced.

The restored VictoriaMetrics data is in `state/victoriametrics`.
The original Grafana and JWT volume backups are retained in
`state/grafana` and `state/grafana-jwt`; the current upstream app no longer
includes a Grafana service. The original compressed snapshot is in `backups/`.

Logs use Docker's rotating local driver. Yandex instance-metadata logging
from the old VM is not enabled here. Automatic uploads to the old S3 backup
destination are not enabled by this deployment.

GitHub Actions deploys successful `master` builds via `scripts/deploy-vm.sh`.
It connects as `deploy`, verifies the VM's Ed25519 host key, pulls with
`--ff-only`, builds before replacing containers, and waits for health checks.
The deployment files are tracked in Git. A manual deployment uses:

```sh
bash scripts/deploy-vm.sh
```

Repository Actions secrets:

- `REMOTE_HOST`: VM address.
- `REMOTE_USER`: `deploy`.
- `REMOTE_PATH`: `/home/deploy/dvoretskii`.
- `SSH_KEY`: a dedicated CI private key; its public key is in `authorized_keys`.
- `SSH_HOST_KEY`: the VM's `ssh-ed25519` host public key, including key type.

Before updating the code, back up the active database. Git pulls from
`KmXK/dvoretskii_bot`.

### Admin log access

A signed-in bot admin can open `/api/admin/logs?limit=100` on the Mini App
domain. The response is UTF-8 plain text, oldest line first. The default is
100 lines, with a maximum of 500 lines from the most recent 256 KiB. The bot
writes its Python log records to `data/logs/bot.log` and keeps one rotated
file of about 2 MiB. Both files survive container replacement. Collection
starts with the first launch of this version.

For an agent, generate a random bearer key on its host. The following
command saves a private curl header file and prints the digest for the VM:

```sh
python3 - <<'PY'
import hashlib, os, secrets
from pathlib import Path

directory = Path.home() / ".config/dvoretskii"
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
token = secrets.token_urlsafe(32)
fd = os.open(directory / "logs.header", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as stream:
    stream.write(f"Authorization: Bearer {token}\n")
print(hashlib.sha256(token.encode()).hexdigest())
PY
```

Set `LOGS_READER_TOKEN_SHA256` to that digest and `LOGS_READER_ADMIN_ID` to
the Telegram ID of the global bot admin granting access in the VM's `.env`.
Recreate the bot container to pick up environment changes. The API checks
the owner's current admin role on every request. To revoke the key, clear
the digest and recreate the container.

```sh
curl -fsS -H @"$HOME/.config/dvoretskii/logs.header" "https://${DOMAIN}/api/admin/logs?limit=50"
```
