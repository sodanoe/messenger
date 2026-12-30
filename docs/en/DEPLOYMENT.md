# Deployment

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/DEPLOYMENT.md) ([local](../DEPLOYMENT.md))

> **PostgreSQL 16 → 19.0 and Redis 7 → 8.12.2.** The new Compose definitions use distinct `pg19_data` and `redis8_data` volumes (the VPS config uses `pg19_data_v2` and `redis8_data_v2` to retain the first staged copy); PostgreSQL 19 mounts the parent `/var/lib/postgresql`. Do not launch the new Compose in an existing VPS project until an approved maintenance window, stopped writes, verified logical DB/Redis and media backup, restore in new volumes, and readiness checks. For standalone installations, back up using the previous release and restore with the new release into a **new** project. Retain the old volumes/images/configuration; do not delete them. Restoration requires re-login and reissuance of recovery codes, tokens and webhooks; outgoing deliveries are cancelled. Rollback to the old stack is possible before new writes. Redis 8 offers AGPLv3, RSALv2 or SSPLv1 alternatives: [licensing](https://redis.io/legal/licenses/).

Engine images are built locally with `bash deploy/engines/build.sh` from immutable official digests with patched Alpine packages. PostgreSQL uses vetted `su-exec 0.3+` for privilege dropping rather than the outdated Go gosu binary. Standalone installation prepares them automatically; on a VPS run the command in the source checkout before starting the new Compose. These local tags are never pulled from an external registry. Export the built images for offline installation. Existing engine layers are refreshed separately with a backup and controlled db/redis restart.

## Self-hosted: a complete standalone stack

New installations do not require a separate VPS script, Nginx, Node.js or Python on the host. You need Docker Engine, Compose v2 with `up --wait`, Bash, curl, and openssl.

```bash
bash install.sh
```

The installer creates a mode-600 `.env.selfhost` with independent random keys, builds backend and frontend images, starts PostgreSQL and Redis, initializes an empty database with `bootstrap_db`, and starts the API and SPA behind Nginx. The administrator password is requested interactively on first installation (for automation, `ADMIN_PASSWORD` may be supplied in the environment; do not save it to a file). Rerunning the installer preserves the administrator and `.env.selfhost`; an unknown database revision is rejected. For schema updates, use the backup-and-Alembic update procedure, not bootstrap.

The default address, `http://127.0.0.1:8080`, is local only. Database, Redis and API ports are not published. PostgreSQL, Redis and media use separate named volumes; do not remove them with `down -v`. Management commands:

```bash
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml ps
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml logs -f app
docker compose -p messenger-selfhost --env-file .env.selfhost -f deploy/selfhost/compose.yml down
```

`MESSENGER_PORT` in `.env.selfhost` sets the port (8080 by default). Never publish plain HTTP on the internet or an untrusted network. For remote access, keep the bind on loopback, configure an external HTTPS proxy/tunnel, set `COOKIE_SECURE=true`, and restart the stack. If the external proxy does not forward the trusted client address, sign-in rate limiting will be shared by its clients. Do not set `MESSENGER_BIND=0.0.0.0` without understanding that risk.

For a separate test installation, set `MESSENGER_PROJECT`, `MESSENGER_ENV_FILE` (outside the repository), and a separate port. The installation smoke test requires Python 3 and websockets>=13: `bash tests/ops/install_smoke.sh` creates a random isolated project, checks the SPA, API, message creation and repeat installation, and removes only its own volumes.

### Backup and migration of an installation

Use an absolute path outside the repository to a directory that does not yet exist.

```bash
# Абсолютный путь вне репозитория, ещё не существующий каталог:
bash install.sh backup /srv/backups/messenger-2026-12-25
```

The script checks readiness, temporarily stops only the selected self-hosted stack's API and SPA, and captures a consistent PostgreSQL and media snapshot, configuration with keys, persistent Redis data (profile statuses, media settings, read positions), schema revision and image IDs. It attempts to resume the source stack after success or failure. This causes a short planned outage; schedule it and do not run an update at the same time. The directory uses mode 700 and its files mode 600. `SHA256SUMS` detects accidental corruption, not malicious tampering. The backup contains confidential media and secrets: encrypt it before storage or transfer and never commit it.

Restore only on a new host or in a new empty Compose project. The local images matching the backup's version must be present (see offline transfer below). If the source runs on the same host, use a different port. For example, on a server with no existing messenger-selfhost project or .env.selfhost:

```bash
# На новом сервере, где ещё нет messenger-selfhost и .env.selfhost:
bash install.sh restore /srv/backups/messenger-2026-12-25
```

`install.sh restore` checks checksums and the absence of existing containers, network, volumes and environment file, restores PostgreSQL, media and allowlisted Redis data, verifies the encryption key and readiness, and only then starts the API and SPA. Old refresh sessions, access tokens, WS tickets, and presence are not restored: users sign in again. Machine API tokens and incoming/outgoing webhook credentials in the restored database are revoked, pending or incomplete outgoing deliveries are cancelled, and the outbound host allowlist is emptied before API startup. Starting with 0.9.48, personal password recovery codes are also deleted in a restored copy; users must generate new ones. Integration configuration remains visible; issue new credentials and explicitly allow required outgoing domains only after validation. A normal update preserves active credentials, queue, and personal recovery codes in the source installation. The restored instance defaults to local HTTP on loopback; configure HTTPS before network access. The source remains untouched if restore fails; a partially restored **new** project remains for diagnosis and is not reported as successful. Never restore over a live project.

For testing or migration on the same host, assign a new `MESSENGER_PROJECT`, new `MESSENGER_ENV_FILE` outside the repository, and `MESSENGER_PORT`. Tag the prepared images as `<project>-api:local` and `<project>-web:local`. Do not switch live traffic until you verify sign-in, history and media.

### Updating a self-hosted installation

Download and verify the required release, check out its Git commit, then run in that checkout:

```bash
bash install.sh update /srv/backups/messenger-before-update
```

New images are built under separate temporary tags while the old API continues running. The update script saves the old images under `pre-update-*` tags, stops the API and SPA, and captures a consistent backup via `install.sh backup --keep-stopped`. Alembic runs from the candidate image; the script checks the key, schema revision and dependencies before starting the new containers. Do not run a manual deploy concurrently. Building requires dependency access; prepare compatible images ahead of time for an offline release.

If validation fails after migrations begin, the script attempts to leave the API and SPA stopped, because the old image may not support the changed schema. The backup and old images remain available. Do not perform automatic downgrades or use `down -v`. For safe rollback, restore the backup into a new stack using matching old images, validate it, and only then switch traffic. Users temporarily cannot send messages during the update.

### Offline installation

On a connected machine with the same processor architecture, in the intended commit's checkout:

```bash
bash install.sh --prepare-images
docker save messenger-postgres:19.0-r1 messenger-redis:8.12.2-r1 messenger-selfhost-api:local messenger-selfhost-web:local | gzip > messenger-images.tar.gz
sha256sum messenger-images.tar.gz > messenger-images.tar.gz.sha256
```

Transfer the archive, checksum and checkout of the same commit to the isolated server. **Do not transfer `.env.selfhost` from the build machine:** installation generates independent keys. Docker and Compose v2 must already be installed.

```bash
sha256sum -c messenger-images.tar.gz.sha256
docker load -i messenger-images.tar.gz
bash install.sh --offline
```

`--offline` checks all four images locally and never builds or pulls from a registry. Swagger UI and ReDoc documentation assets (including JS, CSS and icons) are bundled in the backend image; no CDN or Google Fonts requests are necessary. User-posted external links may lead to the internet, but the service itself does not require outbound access for ordinary operation.

The remaining sections describe the older VPS topology, which the standalone installer does not change.

## 1. Production topology

```text
Internet
   │
   ▼
Nginx (TLS, статика SPA, прокси)
   │ 127.0.0.1:8000
   ▼
Docker Compose
   ├── app    (FastAPI + Uvicorn, образ messenger-backend)
   ├── db     (PostgreSQL 19.0, без публикации порта)
   └── redis  (Redis 8.12.2, только 127.0.0.1)
```

Media is a host bind mount. PostgreSQL does not publish a port; Redis and API publish only to loopback (`127.0.0.1:6379` and `127.0.0.1:8000`). Only Nginx should be reachable externally.

## 2. Requirements

- Linux VPS (Ubuntu/Debian), 2+ CPUs, 2+ GB RAM, space for PostgreSQL and media.
- Docker Engine and Compose v2.
- Nginx.
- Certbot (Let's Encrypt).
- Domain with an A record pointing to the server.
- Ports 80 and 443 open.

## 3. Preparing `.env`

Copy `.env.prod.example` to `.env` and fill in the values. The Russian placeholders in the snippet indicate a strong password and 64 hexadecimal characters, respectively; generate real, independent secrets.

```dotenv
POSTGRES_USER=messenger
POSTGRES_PASSWORD=<сильный пароль>
POSTGRES_DB=messenger

MEDIA_HOST_PATH=/home/your_vps_user/messenger/media

JWT_SECRET=<openssl rand -hex 32>
JWT_EXPIRE_MINUTES=60

CRYPTO_KEY=<64 hex-символа: openssl rand -hex 32>

ADMIN_USERNAME=admin
RICH_V1_WRITE_ENABLED=false
COOKIE_SECURE=true
```

Requirements:

- `CRYPTO_KEY` is exactly 64 hexadecimal characters (32 bytes). Losing it makes history unreadable.
- `JWT_SECRET` and `CRYPTO_KEY` must be independent.
- Use `COOKIE_SECURE=true` with HTTPS (the supplied VPS Compose uses the application's secure default).
- Do not commit `.env` or bake it into an image.

`MEDIA_HOST_PATH` is an absolute host path mounted as `/app/media`. It must exist and be writable by the container user. Without it Compose fails with `Set MEDIA_HOST_PATH in .env`.

## 4. Building

### Backend

```bash
docker build -t messenger-backend:latest .
```

The multi-stage Dockerfile installs dependencies in a builder, copies only runtime libraries and code into the final image, and runs as the unprivileged user `appuser`.

### Frontend

```bash
cd frontend
npm ci --legacy-peer-deps
npm run build
```

The output is `frontend/dist/`. Copy its contents to the Nginx document root, such as `/var/www/messenger`. For same-origin deployment, leave `VITE_API_URL` empty so the client uses the page's origin.

For Docker builds from the root of the repository, pass `--build-arg VITE_BUILD_SHA="$(git rev-parse --short=12 HEAD)"` (see [frontend/README.md](../../frontend/README.md)). Check `/version.json` after publication and compare its SHA to the profile or sign-in screen. Example SPA Nginx location: `location = /version.json { try_files $uri =404; add_header Cache-Control "no-store"; }`.

## 5. First startup

Prepare the selected VPS project's image and environment. Start only the infrastructure first and wait for readiness:

```bash
docker compose -f docker-compose.prod.yml up -d --wait db redis
```

For an **empty** database, initialize the tables and primary administrator in a one-off container. The password is requested interactively:

```bash
docker compose -f docker-compose.prod.yml run --rm --no-deps --pull never app python -m app.scripts.bootstrap_db
```

For an **existing** database, use the update procedure below, with the old API stopped and a consistent backup. Do not bootstrap instead of migrating.

After successful initialization or migration, check readiness from that same image and then start the API:

```bash
docker compose -f docker-compose.prod.yml run --rm --no-deps --pull never app python -m app.scripts.check_ready
docker compose -f docker-compose.prod.yml up -d --wait --no-build --pull never app
bash deploy/check-ready.sh
docker compose -f docker-compose.prod.yml ps
```

The application does not apply migrations automatically. Do not expose API traffic before database readiness.

## 6. Nginx

The supplied [deploy/nginx_vps.conf](../../deploy/nginx_vps.conf) template terminates TLS, serves the SPA, routes legacy and `/api/v1` endpoints, WebSocket, and protected media. Customize `messenger.example.com`, certificate paths and `root /var/www/messenger`. Check with `nginx -t` before reload. The template already contains freshness rules for SPA, service worker and `/version.json`, SPA CSP, HSTS only under TLS, and disables caching of authenticated API requests. Update a live external config separately, preserving private webhooks, TLS and paths. Never replace an existing config blindly.

Protected media uses the Bearer `Authorization` header; WebSocket requires `Upgrade`/`Connection`. `client_max_body_size 25M` must exceed `MEDIA_MAX_UPLOAD_MB`.

`/media/emojis/*` can be served directly from `MEDIA_DIR/emojis`, though FastAPI StaticFiles serves them in the current topology.

**When switching to API v1:** proxy `/api/v1/` without stripping the prefix (no trailing slash on `proxy_pass`). The newer React client uses v1 for API and WebSocket. The refresh cookie path changed, so older sessions may require a one-time sign-in. Legacy API remains for compatibility.

Never configure `alias` or `root` for all of `/media/`: this bypasses FastAPI membership and ownership checks. Remove such a rule, or replace it with an uncached proxy forwarding Authorization. Previously public-cached files cannot be retroactively revoked. Check `nginx -t` before deployment, and after reload confirm that unauthenticated GET requests to a random test path `/media/private-check.jpg` and `/api/v1/media/private-check.jpg` return 401. Only use test users to verify access to existing attachments.

## 7. External webhook and manual deployment

Use `bash install.sh` for standalone installation and `bash install.sh update /path/to/backup` for updates. The older VPS topology uses `Dockerfile`, `docker-compose.prod.yml`, the [Nginx template](../../deploy/nginx_vps.conf), and `deploy/check-ready.sh`; these paths are unchanged. The old SSH `deploy.sh` template was removed because it duplicated manual steps without migrations or QA checks.

Private webhook scripts (`server_deploy.sh`, `webhook.py`) and their secrets remain on the host, outside the repository. Keep the server's own `$DATA/.env`; do not replace it with a local environment. Verify the `tests` target on a disposable stack first, and use your verified webhook for backend, frontend and full deployment. Ensure the container user can write to the media directory.

Both temporary API workers after bootstrap and the live API after recreation must pass `bash deploy/check-ready.sh http://127.0.0.1:PORT`. After migrations and before switching the latest tag, the candidate container runs `python -m app.scripts.check_ready` with the same Compose override. A failure stops deployment; completed migrations are never automatically rolled back. On an empty database, only the key's format can be checked. With history, one of the three most recent nonempty ciphertexts must decrypt. If it fails, restore the key from a backup and check record integrity. Do not generate a new key for an existing database.

### External deployment credential rotation (operator-controlled)

This is separate from a Messenger upgrade and application-key rotation. The actual provider and private deployment configuration depend on the installation; this public repository does not hold that credential.

1. Obtain the owner's separate approval and agree on a window. If the old credential has been disclosed, treat it as compromised: the owner pauses automated deployments and revokes it in the provider's interface; restoring automation must not require using the old value again. There is no need to change the stack that is already serving traffic.
2. Only the owner, using their verified provider and secret-store interfaces, checks the purpose and minimum required permissions for that deployment credential, then issues a limited-lifetime replacement. Assign it to the approved integration, not the application, and enter it directly in the corresponding protected secret store. Never send the value (even a fragment) in chat, a task record, logs, Git, a URL, or command arguments. Do not copy the host's private environment file or replace `JWT_SECRET`, `CRYPTO_KEY`, database passwords, or other independent keys.
3. Verify in the provider's interface that the old credential is revoked and in the configured integration that the replacement entry is selected (without viewing its value). Use a supported read-only connection check or the approved QA `tests` target on a separate disposable stack. Do not initiate a production deployment just to check the token or test revocation by resending the old credential.
4. After the check, the operator verifies that the normal running API still returns `200` for local `GET /health/live` and `GET /health/ready`, that the web interface and version reporting remain accessible, and that the running image/revision matches expectations. If validation fails, leave automation disabled. Configuration rollback may restore verified original settings with a **new valid credential**, never with the disclosed value; the owner can issue another replacement if needed. Do not roll back the database, restart the running stack, or change data merely for this rotation.
5. Record only the date, separate approval, provider-confirmed revocation, verified replacement, readiness result and any unresolved issues in the task. Do not record the credential value, fragment, hash, or an authorization-bearing URL. Close the task only after the owner confirms revocation and validation of the replacement integration succeeds. This runbook is not evidence that a rotation has happened.

Runtime packages are pinned in `requirements.lock` for Linux and Python 3.15. To update dependencies, resolve `requirements.txt` without its `-c` line in a clean environment, export versions with `python -m pip freeze`, inspect the diff, run `pip check`, build and test. Test tooling and base images are updated separately.

## 8. Updating an existing VPS

For standalone use `install.sh update`, which manages shutdown, backup and migrations. For an existing VPS, schedule a short maintenance window. First build a separate `messenger-backend:candidate` image, run QA on an isolated stack, and prepare the static frontend. The existing API keeps running until maintenance begins.

1. Verify the correct Compose project, environment and volumes. Save the actually running image ID under a separate old-image tag. Stop the API, exclude other writers to the database and media, and make a consistent backup (section 9). Do not replace `latest` before validating the backup.
2. After tests and backup, tag the verified candidate as the image expected by Compose. Run migrations from a **one-off container of the new image**, not via `exec` in the old container.

Run the following during maintenance, only after the old API is stopped and the backup has succeeded:

```bash
docker tag messenger-backend:candidate messenger-backend:latest
docker compose -f docker-compose.prod.yml run --rm --no-deps --pull never -T app python -m alembic upgrade head
docker compose -f docker-compose.prod.yml run --rm --no-deps --pull never -T app python -m app.scripts.check_ready
```

Only if both checks succeed, publish the matching SPA build, start the API and check readiness:

```bash
docker compose -f docker-compose.prod.yml up -d --wait --no-build --pull never app
bash deploy/check-ready.sh
docker compose -f docker-compose.prod.yml logs --tail=100 app
```

Verify sign-in and history with a test account, and the expected SHA in `/version.json`; then restore traffic. Normal updates preserve active credentials, sessions, integration queue and, from 0.9.48, personal recovery codes.

**If failure occurs after migrations start, keep the old API stopped.** Do not automatically start the old image against a changed schema. Migration backward compatibility is not guaranteed and blue/green deployment is not implemented. Safe rollback means restoring a verified backup into a separate new stack with matching old images and validating before switching traffic. Never automatically downgrade or use `down -v`.

### Rich-v1 schema 48: migration separate from activation

`RICH_V1_WRITE_ENABLED=false` is normal fresh-install startup, migration and controlled verification of new build. Flag blocks only rich mutations, not all writes: keep ordinary public traffic/writers stopped before verification. Schema `48_rich_message_content` additive to `47_factor_session_epoch`, old bytes untouched, **downgrade unconditionally refused**, old47 binary incompatible with schema48 (startup/readiness guard). No rolling/blue-green with old workers on same DB after SQL. Never run old API, fake stamp or clear rich rows to roll back.

1. Before DB changes record exact image/revision of new and old components, stop **all** old API/WS/outbox writers and exclude automatic restart before SQL. Verify current schema47; create verifiable consistent schema47 portable DB dump + media + allowlisted persistent Redis + protected env/key, checksum manifest; preserve matching old images separately. Existing TOTP/session epoch and history bytes must remain. If preflight/backup guard not met before migration, stop, do not start SQL.
2. Run standard migration only from exact new image while old workers stopped. After migration never run old image; `python -m app.scripts.check_ready` in matching candidate image before switching traffic checks exact revision, key/owner/Redis/media and full TOTP/rich integrity (rich keyset batches32, overall timeout60s). Failure/timeout fail-closed, at least do not expose API/SPA, do not weaken check. Live readiness/start is bounded rich sample, not full verification.
3. Verify new backend/SPA build of same exact SHA and actual capabilities of both API workers via correct route; initially writes OFF (`GET /api/v1/capabilities`, HTTP200, `Cache-Control: no-store`, `rich_v1_write_enabled:false`) and existing readable history. Verify migration, ACL, recovery, OLD/OFF and rich/ON on separate disposable stack; physical devices/full portable restore are separate gates, not implied by logical SQL test. Normal deployment must not enable new flag automatically.
4. **Separate operator activation** only after full gate for matching build. Verify runtime env of all workers and actual capability/no-store, matching assets/version; enabling flag is not schema change. Reversible same-image `RICH_V1_WRITE_ENABLED=false` stops new rich mutations (`409`) but retains all rich reads/history/schema, does not convert messages. Do not use old binary to disable.

Safe rollback before SQL only with verified unchanged schema47 and matching old image; after SQL no downgrade/old binary, fix forward or separately restore verified matching pre-migration backup into new project with correct key and explicit boundary of subsequent writes lost. If rich writes were enabled, preserve current schema48 backup in particular. See [operations](OPERATIONS.md). Instructions, not a claim of actual production activation/restore.

## 9. Backups and recovery of an existing VPS

### Backup contents

| Data | Method | Frequency |
|---|---|---|
| PostgreSQL | `pg_dump` with API stopped | Daily and before an update |
| Media | `tar` / `rsync` while DB and media writers are stopped | Together with DB |
| `.env`, JWT/crypto keys, Compose and Nginx | Protected copy | On change and before updates |
| Redis | Only allowlisted persistent profile, read and media settings, if needed | Together with DB |

History cannot be decrypted without `CRYPTO_KEY`. Protect backups and keep the key securely available for recovery. Never transfer an entire Redis RDB/AOF to a restored copy: it may contain sessions and temporary secrets.

### Recovery

For standalone, use the built-in `install.sh restore` (new empty project only). An existing VPS needs an operator-specific recovery plan matching its real topology and variables. The repository provides no universal script to overwrite the data of an existing VPS.

1. Prepare a **new isolated** project and volumes with matching images and the correct `CRYPTO_KEY`. Keep API, SPA and external outgoing integrations disabled.
2. Restore the consistent PostgreSQL and media snapshot. Restore only allowlisted persistent Redis data as in `app.scripts.selfhost_state`; do not restore old sessions, refresh/access/WS tokens, presence or password reset codes from Redis.
3. Before starting the API, revoke old machine API tokens and incoming/outgoing webhooks in the restored database, cancel pending or incomplete outgoing deliveries, and clear `OUTGOING_WEBHOOK_ALLOWED_HOSTS`. Starting in 0.9.48, delete personal recovery codes as well. The reference procedure is [deploy/selfhost/restore.sh](../../deploy/selfhost/restore.sh); do not apply its SQL to the source live database.
4. Check schema revision, key, media, Redis and readiness, allowing local test access only. Verify sign-in, history and media. Users must sign in again, obtain new integration credentials, and generate new personal recovery codes if needed.
5. For service recovery after an incident, switch traffic only after validating the new copy. Do not automatically resume outgoing integrations.

## 10. Monitoring

- `docker compose -f docker-compose.prod.yml ps` — service status.
- `docker compose ... logs -f app` — application errors.
- `df -h` and `du -sh <media>` — disk and media.
- `docker compose ... exec db pg_isready` — PostgreSQL.
- `docker compose ... exec redis redis-cli ping` — Redis.
- `GET /health/live` checks the process. `GET /health/ready` verifies schema revision, history readability, Redis and media directory permissions. It returns HTTP 503 on failure. Use the local API port.

Recommended: disk-capacity alerts, alerts for increasing error logs, and monitoring of media usage.

## 11. Public deployment checklist

- [ ] HTTPS and HTTP redirect.
- [ ] `COOKIE_SECURE=true`.
- [ ] Strong `POSTGRES_PASSWORD`, `JWT_SECRET` and `CRYPTO_KEY`.
- [ ] `CRYPTO_KEY` stored securely.
- [ ] PostgreSQL and Redis inaccessible externally.
- [ ] Nginx serves the SPA and proxies API, WS, and media.
- [ ] `client_max_body_size` exceeds the upload limit.
- [ ] Trusted proxy settings for rate limiting (`FORWARDED_ALLOW_IPS`).
- [ ] Security headers (CSP, HSTS, X-Frame-Options, Referrer-Policy).
- [ ] Restrict or disable interactive `/docs` access as appropriate.
- [ ] Backups configured and recovery tested.
- [ ] Sticker deletion authorization checked (see [Security](SECURITY.md)).
- [ ] Dependencies updated and build verified.

## 12. Known deployment asset limitations

- No CORS: frontend and API require a common origin.
- Media uses one local volume; multiple hosts require shared storage or S3.
- `frontend/.env.production` is empty by default: the client uses the page's origin. `VITE_API_URL` can specify an API location, but does not itself configure cross-origin access.


### TOTP: migration and activation

See [TOTP_BACKEND](TOTP_BACKEND.md) for mandatory old-worker quiescence, migration/rollback/restore guard and operator recovery. TOTP shipped in 1.2.0. New factor enrollment defaults to disabled; verify the compatible client, migration, and recovery workflow before enabling it.

### Updating to 1.3.4: albums and rich images

Migrations 49–51 add account font size, ordered message attachments, and channel posting policy. The legacy single attachment is preserved without rewriting old rows. Stop writes and keep a verified complete backup before updating. Migration 50 cannot be downgraded through Alembic because doing so would lose extra image references. After a migration failure, fix forward or restore the verified matching backup in a separate project. Do not start older API workers against the new schema.

### Updating to 1.3.5: categories and optional services

Migrations 52–54 add personal categories and default-off background notification groundwork. Stop all writers and verify the matching backup before SQL. Retain the old build and volumes; do not run old API workers against the new schema. GIPHY and Web Push do not activate automatically: separate provider configuration and user consent are required, and physical-device verification remains separate.
