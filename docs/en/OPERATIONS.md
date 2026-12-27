# Operations

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/OPERATIONS.md) ([local](../OPERATIONS.md))

## 1. Directories and files

| Path | Purpose |
|---|---|
| `MEDIA_DIR/YYYY/MM/DD/<uuid>.<ext>` | Legacy message attachments |
| `MEDIA_DIR/blobs/YYYY/MM/DD/<uuid>.<ext>` | Physical deduplicated attachments (0.9.51) |
| `MEDIA_DIR/avatars/users/<uuid>.<ext>` | User avatars |
| `MEDIA_DIR/avatars/chats/<uuid>.<ext>` | Group avatars |
| `MEDIA_DIR/emojis/<shortcode>_<hex>.<ext>` | Custom stickers |
| `MEDIA_DIR/.orphaned/<timestamp>/...` | Orphan-file quarantine |

Database paths use the prefix `/media/...`; paths on disk are relative to `MEDIA_DIR`. New logical API URLs resolve to physical blobs only after ACL and are not filenames on disk. Migration 39 leaves legacy paths intact. Once blobs exist, downgrade is refused; roll forward or restore a verified earlier backup, accounting for writes since that backup.

## 2. Media cleanup

From 0.9.54 the Storage and media panel offers explicit **read-only diagnostics**: unmanaged-reference candidates older than one day, quarantine and separate retention records (including old live attachments). No names/paths; bounded scan up to 10,000 entries/1,000 candidates and database timeout, with partial results clearly indicated. Directory traversal does not follow symlinks. The report neither holds the global upload lock nor deletes files. Existing CLI remains available for a complete report. From 0.9.55 the primary administrator can separately preview quarantine, restore or purge, then explicitly confirm the selected batch (up to 100 files) with the current password. Quarantine is reversible, purge is permanent and only unreferenced files quarantined at least 7 days qualify. The single-use five-minute ticket is bound to the active session. Server rechecks references and metadata under the shared lock; atomic renameat2 no-overwrite with no unsafe fallback on unsupported filesystems. Partial/uncertain outcomes are explicit and require a new report, not auto-retry. Keep MEDIA_DIR/volume under one trusted operator; do not modify roots or files concurrently outside the application. Never directly expose MEDIA_DIR or .orphaned through an Nginx alias. Attached-file retention remains separate and unchanged. Restored files receive a fresh modification time, so the 24-hour safety grace for normal orphan candidates starts again by design.


**Important:** `MEDIA_TTL_DAYS` is the retention policy for old attachments, including ones still attached to messages. It is not orphan detection. Do not reduce the TTL to clean up orphan files.

The background task in `app/main.py`:

- Starts 10 seconds after application startup.
- Runs hourly, processing up to 1000 records per pass.
- Acquires PostgreSQL advisory lock `0x4D534743` so only one worker runs cleanup.
- Removes `media_files` records older than `MEDIA_TTL_DAYS`, even if the message remains.
- Removes unfinished uploads without messages after `MEDIA_UNATTACHED_TTL_HOURS` (24 hours), and deleted-message attachments without live references on the next cleanup.
- Immediately frees an attachment when a message or chat is deleted if no other live message refers to it; reference checking and database removal are atomic, and physical file removal occurs after commit.
- Retains non-expired attachments even if the quota is exceeded.
- Commits the transaction before removing files from disk.

The global quota counts physical `media_blobs`, legacy `media_files` without blob_id, and personal and group avatars. Per-user quota counts every logical attachment and personal avatar, including repeats. Identical originals from one account with the same server-computed SHA-256 and transform profile use no additional physical storage; logical URL, name and lifetime remain independent. No cross-account deduplication. No recompression of legacy files; physical files are removed after the last reference and commit. From 0.9.52, WebCrypto preflight on HTTPS/localhost can skip transmitting original bytes only when the account owns an accessible upload and the transform profile matches. A miss or plain HTTP LAN transmits bytes for independent server validation. Public stickers have separate count and size limits. The default upload limit is 20 MiB (`MEDIA_MAX_UPLOAD_MB`). The primary administrator can lower the active limit in Storage without restart, never above the installation ceiling; it applies to attachments and avatars. The browser checks the live policy before uploading, and the server independently checks bytes. Raising the ceiling requires server configuration, Nginx `client_max_body_size` with multipart overhead, and memory controls. The storage overview is available to administrators, timestamped and cached for 30 seconds, and does not perform cleanup. It excludes stickers and orphan files from quota accounting; do not sum database size with filesystem usage.

The global limit `MEDIA_STORAGE_LIMIT_MB` defaults to 2048 MiB (HTTP 507); the per-user `MEDIA_USER_LIMIT_MB` defaults to 0 (disabled; HTTP 413 if exceeded). New attachments, avatars and emojis also check `MEDIA_MIN_FREE_MB` (128 MiB). Other processes may consume disk space concurrently; monitor it independently. Limits come from the application environment, passed through by Compose templates.

Video posters (0.9.69) are bounded JPEG BYTEA rows in PostgreSQL, one per blob: their actual bytes count toward global and per-user quotas and database size rather than separate media file size. The browser extracts the frame; no server video processing runs. Deleting the last physical blob cascades to its poster.

Metadata is flushed before files are written. If a database commit outcome is uncertain, files are preserved to protect confirmed records. After such warnings and regularly (for example daily), inspect the report `python -m app.scripts.orphan_media` with no flags. It ignores files newer than one day. Quarantine and removal are separate actions after review.

For manual cleanup (check retention policy and backup first):

```bash
python -m app.scripts.cleanup_media
```

Cleanup does not touch avatars or stickers (separate tables), files without a corresponding `media_files` record, or files already removed from the database but left on disk. `orphan_media` finds candidates for the latter.

## 3. Orphan files

`python -m app.scripts.orphan_media` compares physical files against `media_files`, `media_blobs`, `user_avatars`, `chat_avatars` and `custom_emojis`.

| Mode | Command | Purpose |
|---|---|---|
| Report | `python -m app.scripts.orphan_media` | Lists candidates without changing files |
| Quarantine | `python -m app.scripts.orphan_media --quarantine` | Moves candidates to `.orphaned/<timestamp>/` |
| Restore | `python -m app.scripts.orphan_media --restore` | Returns quarantined files when needed |
| Purge | `python -m app.scripts.orphan_media --purge` | Removes files quarantined for over seven days |

Rules:

- Before running, confirm that `MEDIA_DIR` and `DATABASE_URL` point to the same stack as the API.
- The script takes the same advisory lock as scheduled cleanup; a conflict reports that media cleanup is already in progress.
- Files are checked for symlinks and changes during scanning.
- Run the no-flag report first, then `--quarantine` and, only after review, `--purge`.
- Never run on production without a media backup.

## 4. Redis

Redis stores refresh-session markers and generations, presence leases, offline inbox, group read positions, profile statuses, media setting overrides, and rate-limit counters.

### Restarting Redis

```bash
docker compose -f docker-compose.prod.yml restart redis
```

Restarting Redis is not equivalent to deleting its data. Standalone uses a persistent volume and AOF; VPS uses a persistent volume with Redis persistence settings. If keys are lost:

- Users must sign in again if refresh markers are gone.
- WebSocket connections reconnect and receive `resync_required`.
- Presence and offline inbox reset.
- Media settings reset to `config.py` defaults.
- Group read positions fall back to `start`.

### Cleanup

Do not use `FLUSHALL` or mass deletion of Redis keys for routine maintenance. It resets authentication, rate limiting, read positions, settings, and temporary password recovery codes. Revoke sessions through the admin interface or the user's own active-session list. For diagnosis, use `SCAN` to inspect the relevant prefix on the correct stack; plan targeted changes only after backup and evaluating effects.

## 5. Backups

For standalone Compose, use `bash install.sh backup /absolute/path/to/new-backup` and `bash install.sh restore /absolute/path/to/backup`. They copy a consistent DB and media snapshot, keys and persistent Redis settings; restore is restricted to a new empty project. Backup briefly stops API and SPA and resumes them automatically. Old sessions are intentionally not restored. See [Deployment: backup and migration](DEPLOYMENT.md#backup-and-migration-of-an-installation).

The example below is for manual backup of the existing VPS topology. Prepare a protected new directory outside the repository, substitute its absolute path and the actual media path. First identify the project and schedule a maintenance window: API and other writers must remain stopped for the entire consistent DB/media backup. Never run these commands against an unknown stack.

### PostgreSQL and media

```bash
# В защищённом shell, из правильного VPS Compose-проекта, после остановки записи:
umask 077
docker compose -f docker-compose.prod.yml exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > /absolute/path/to/new-backup/database.dump
tar -czf /absolute/path/to/new-backup/media.tar.gz -C /path/to/media .
```

Ensure both commands succeeded and the resulting files are readable and can be verified; resume normal operation unless preparing for an update.

### Configuration

Save protected copies of `.env`, separate JWT/crypto key files (if used), `docker-compose.prod.yml`, and Nginx configuration. Copy only allowlisted persistent Redis settings; never transfer RDB/AOF or sessions to a different installation. History cannot be decrypted without `CRYPTO_KEY`; keep the key securely accessible for recovery.

Before starting a restored copy, revoke machine credentials, cancel outgoing deliveries, disable outbound integrations, and from 0.9.48 remove personal recovery codes. See [Deployment: backups and recovery of an existing VPS](DEPLOYMENT.md#9-backups-and-recovery-of-an-existing-vps).

### Rich-v1: backup, restore and diagnostics

Schema48 rich-v1 requires portable backup of **both** encrypted fields/format, exact schema revision and matching `CRYPTO_KEY`, plus protected env/manifest, media and allowlisted persistent Redis. Do not export decrypted doc/HTML/projection; projection alone does not preserve styles and cannot restore rich. Do not use old47 image with backup48; downgrade refused. Preserve pre-migration backup47 separately with matching old images. Restore only into new empty project by standard procedure, without old sessions/outgoing queue/network; `deploy/selfhost/restore.sh` forces `RICH_V1_WRITE_ENABLED=false` (and TOTP enrollment OFF), common.sh does not inherit flag from outer shell. Stored rich messages readable while OFF; activation separate after verification. Never run restore SQL on source DB.

Before starting restored copy `python -m app.scripts.check_ready` matching image: exact revision, key, owner, Redis/media, complete TOTP and rich integrity (rich keyset batches32, overall timeout60s). Live health/start checks bounded sample up to3 rich rows, does not replace full verification. Wrong key, corrupt doc/projection mismatch or timeout — fail closed, do not enable traffic/writes; check key/backup/revision and arrange separate offline diagnostics with explicit resource budget, do not disable guard. Generic unavailable on individual full read does not authorize changing/deleting ciphertext, no CAS for corrupt item. Do not expose SQL/IDs/content/keys in logs/tickets. Logical separate PG restore tested on synthetic fixture; does not establish physical media/full selfhost/production restore. See [DEPLOYMENT](DEPLOYMENT.md).

## 6. Troubleshooting

| Symptom | Check |
|---|---|
| Nginx `502` | `docker compose ps`, app logs, port 8000 |
| All requests return `401` | `JWT_SECRET`, `COOKIE_SECURE`, cookie domain |
| Messages shown as Base64 | Whether `CRYPTO_KEY` matches the history encryption key |
| WebSocket does not connect | `/auth/ws/ticket`, Redis, Nginx Upgrade headers |
| No realtime but history works | Redis Pub/Sub, `WS pubsub listener` logs |
| Slow history | Page size, `chat_messages` / `message_delivery` indexes |
| Disk usage increases | `du -sh MEDIA_DIR`, cleanup task, orphan report |
| Cleanup already running | Another cleanup or orphan process; wait |
| Login `429` | IP rate limits; trusted proxy settings |

Logs:

```bash
docker compose -f docker-compose.prod.yml logs --tail=200 app
docker compose -f docker-compose.prod.yml logs --tail=200 db
docker compose -f docker-compose.prod.yml logs --tail=200 redis
```

## 7. Incidents

Only the primary administrator can issue a recovery code to an ordinary user, after reentering the administrator password. The user receives a private notice and can cancel the active code in their profile. Keep the primary administrator credentials separate from everyday use.

### Primary administrator password recovery

For ordinary staff, issue a single-use code in the full-screen admin panel. The primary administrator cannot be recovered via the web API. Delegated administrators cannot issue recovery codes to other users. Starting with 0.9.48, users other than the primary administrator may use personal backup codes they generated in advance. If the primary administrator forgets the password, a server operator runs the interactive command in the **current** stack (for standalone use the corresponding project, env-file and Compose file):

```bash
docker compose -f docker-compose.prod.yml exec app python -m app.scripts.reset_owner_password
```

The command asks for the new password twice without echoing it, changes only the existing `ADMIN_USERNAME` account, and revokes sessions and previously issued codes. Do not pass passwords on the command line, in the environment, or in shell history. It requires a TTY, creates no accounts, does not alter chat history, and does not bypass safeguards via HTTP. Sign in again after success.

### Redis unavailable

1. Check the container and logs.
2. Bring Redis up.
3. Restart app if the listener did not reconnect.
4. Verify `GET /health/ready` and sign-in.
5. Users may need to sign in again.

### PostgreSQL unavailable

1. Check disk health and free space.
2. Inspect db logs.
3. Bring up DB, then app.
4. Check current revision (`alembic current`) and readiness. Any migration requires the verified update procedure and backup; never run `upgrade head` automatically on every outage.

### Lost `CRYPTO_KEY`

History cannot be decrypted. Options: recover the key from a secure copy, restore DB and media from a backup made with that key, or start with an empty database (losing history). The key cannot be changed in place: existing messages are encrypted with the old key.

### Disk full

1. If needed, stop the API to prevent further uploads and writes.
2. Identify disk usage with `df -h`, media, logs and backups. Only remove items after checking that backups are not the sole copy and quarantine retention has elapsed.
3. Run the no-flag report `python -m app.scripts.orphan_media` first and review candidates. Quarantine and purge are separate actions. `cleanup_media` may remove old attached files; run it only after checking retention policy and making a consistent backup.
4. Check `MEDIA_STORAGE_LIMIT_MB` and `MEDIA_TTL_DAYS`.
5. Expand the volume if needed and verify readiness before restoring API traffic.

### Cleanup does not remove files

Check whether cleanup is already running (advisory lock), verify write access to `MEDIA_DIR`, and confirm media age exceeds `MEDIA_TTL_DAYS`. Exceeding quota does not trigger deletion by itself. Check free disk space and the orphan report.

## 8. Performance

- History: page of 50 messages, one joined query with reactions and replies; monitor `chat_messages(chat_id)` and `message_delivery(chat_id, version)` indexes as history grows.
- Media: image processing pool of two threads per process; when scaling, increase worker count rather than the thread pool.
- WebSocket: queue of 100 messages per socket; slow clients are disconnected.
- Redis: connection pool up to 100 connections; one Pub/Sub connection per worker.
- PostgreSQL: `pool_pre_ping=True`, no explicit pool size override (SQLAlchemy defaults).

## 9. Capacity

| Resource | Guideline |
|---|---|
| Message | Several hundred bytes plus text and reactions |
| Image | After compression typically tens to hundreds of KB |
| Media | Bounded by `MEDIA_STORAGE_LIMIT_MB` (default 2 GB) |
| History | Grows without a bound; backups grow accordingly |
| Redis | Sessions, presence and inbox; typically tens of MB |

Budget extra disk capacity for PostgreSQL, media, backups and logs.

### Slow first image load

In Network → Timing, inspect `Waiting for server response` separately from `Content Download` for an authenticated GET to `/api/v1/media/...`. Its `Server-Timing` header includes `session` (JWT/Redis), `user` (user lookup and DB connection wait), `acl` (file access check and release of DB connection), and `file` (path validation and stat). If TTFB is much larger than their sum, check proxy/server queue and load. Never share Bearer tokens or cookies from Headers. Migration `15_media_access_indexes` adds indexes for these queries without modifying messages or existing authorization checks. Apply Alembic migrations during the normal deployment process.

## Outgoing integrations

By default `OUTGOING_WEBHOOK_ALLOWED_HOSTS=` is empty: no queue entries, worker or outbound requests. To enable, list exact public HTTPS hosts controlled by the organization, comma-separated (e.g. `hooks.example.org,alerts.example.org`), in the API environment and restart the API through the normal procedure. The standalone Compose template passes this variable through. Private DNS/IP addresses, wildcards and nonstandard ports are deliberately unsupported; never disable TLS or DNS checks. The admin chooses a bot, chat and command. Events include message text, so inform participants. Revoking or disabling a bot stops future deliveries. Delivery is limited to three attempts and one hour; status and overflow are visible in the admin panel. `CRYPTO_KEY` is needed to decrypt signing keys from backups. To stop outgoing requests in an emergency, clear the allowlist and restart the API; old events are cancelled or expire.

**After restoring a new stack:** old bot tokens and webhooks are revoked, outgoing deliveries cancelled, and the allowlist empty. As of 0.9.48, personal recovery codes are removed as well. Users sign in again. Reconfigure integrations only after verifying the stack; do not copy old credentials. Ordinary updates retain integrations, the queue, and personal recovery codes of the source project. Restore only trusted backups and protect `installation.env`, database dumps and media archives.
