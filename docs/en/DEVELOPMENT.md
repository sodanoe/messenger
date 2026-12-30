# Development

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/DEVELOPMENT.md) ([local](../DEVELOPMENT.md))

## 1. Requirements

| Tool | Version |
|---|---|
| OS | Linux or macOS |
| Python | 3.12+ |
| Node.js | 26 (CI and local QA version) |
| npm | Bundled with Node |
| Docker | Engine and Compose v2 with --wait support |
| Ports | 5432 (PostgreSQL), 6379 (Redis), 8000 (API), 5173 (Vite) |

On Windows, use WSL2; setup_local.sh expects Bash and local Docker.

## 2. Quick start

```bash
git clone <repo-url>
cd messenger
bash setup_local.sh
```

The script:

1. Checks the Python version.
2. If .env is absent, copies .env.example with random values for REPLACE_DB_PASSWORD, REPLACE_JWT_SECRET, REPLACE_CRYPTO_KEY.
3. Creates .venv, installs requirements-test.txt (which includes requirements.txt), and downloads pinned local Swagger UI and ReDoc assets with SHA-512 verification. For a manual start, run `python -m app.scripts.fetch_api_docs` once.
4. Checks that DATABASE_URL and REDIS_URL point to localhost and COOKIE_SECURE=false.
5. Starts PostgreSQL 19.0 and Redis 8.12.2 using docker-compose.yml.
6. Runs `python -m app.scripts.bootstrap_db`.
7. Starts Uvicorn with --reload on 127.0.0.1:8000.

On first startup bootstrap prompts for an administrator password (at least 12 Unicode characters and no more than 72 UTF-8 bytes). Sign-in name is ADMIN_USERNAME, default admin. Automation can temporarily pass ADMIN_PASSWORD through the environment; never put the password in shell history or a file. For routine setup use the interactive prompt. Example in Bash:

```bash
read -rsp "Local administrator password: " ADMIN_PASSWORD
printf '\n'
export ADMIN_PASSWORD
bash setup_local.sh
unset ADMIN_PASSWORD
```

Rerunning preserves existing .env, administrator password and keys.

### Using existing PostgreSQL and Redis

```bash
cp .env.example .env
# заполните REPLACE_... и проверьте COOKIE_SECURE=false
bash setup_local.sh --existing-services
```

Fill in the REPLACE placeholders and ensure COOKIE_SECURE=false before starting. The script does not overwrite existing .env. Use only your own local DB and Redis; loopback alone does not imply a disposable stack.

## 3. Frontend

In a second terminal:

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

- Open http://127.0.0.1:5173.
- Vite proxies /api/v1 (current client), plus legacy /auth, /users, /contacts, /chats, /channels, /mentions, /search, /media, /admin, /emojis and /ws to http://127.0.0.1:8000.
- Alternate backend: `VITE_PROXY_TARGET=http://127.0.0.1:8001 npm run dev`.
- Leave VITE_API_URL empty for local development; client uses window.location.origin.

Checks:

```bash
cd frontend
npm run lint
npm run build
```

Rich-v1 is separate visual mode (ProseMirror, canonical doc in [API](API.md)), not Markdown conversion. Shared main/thread/inline editor selects mode via backend `/api/v1/capabilities`, stores rich draft/retry snapshot separately from existing Markdown string. Server authoritative validation/mentions/revision; shared golden fixture `tests/fixtures/rich_v1.json` for Python/JS, literal projection and payload/pagination behavior aligned. Test both modes on disposable (`rich-browser`, `rich-browser-matrix` and old OFF suite), not by enabling production flag for development; see [TESTING](TESTING.md).

## 4. Configuration

app/core/config.py reads environment and .env through pydantic-settings with extra="ignore" (unknown variables ignored).

| Variable | Required | Default | Description |
|---|---|---|---|
| DATABASE_URL | yes | — | postgresql+asyncpg://... |
| REDIS_URL | no | redis://localhost:6379 | Redis |
| JWT_SECRET | yes | — | HS256 key |
| JWT_EXPIRE_MINUTES | no | 15 (application); 60 (production Compose template) | Access-token lifetime |
| COOKIE_SECURE | no | true | false only for local HTTP |
| CRYPTO_KEY | yes | — | 64 hexadecimal characters (32 bytes) |
| ADMIN_USERNAME | no | admin | Primary administrator username |
| MESSAGE_WRITE_LIMIT_PER_MINUTE | no | 300 | Per-account shared message write limit per minute (30–5000) |
| OUTGOING_WEBHOOK_ALLOWED_HOSTS | no | empty | Comma-separated exact public HTTPS hosts; empty disables worker |
| TOTP_ENROLLMENT_ENABLED | no | false | Gates new MFA enrollment, never bypasses enrolled factors |
| RICH_V1_WRITE_ENABLED | no | false | Enable new v1 rich mutations only; reads independent of flag |
| MEDIA_DIR | no | /app/media | Media directory, locally ./media |
| MEDIA_MAX_UPLOAD_MB | no | 20 | Upload limit |
| MEDIA_STORAGE_LIMIT_MB | no | 2048 | Storage limit in MiB |
| MEDIA_USER_LIMIT_MB | no | 0 | Per-user attachment quota in MiB; 0 disables |
| MEDIA_MIN_FREE_MB | no | 128 | Free disk reserve for uploads in MiB |
| MEDIA_MAX_SIZE | no | 1024 | Maximum image dimension in pixels |
| MEDIA_COLORS | no | 64 | Legacy palette parameter; currently unused |
| MEDIA_QUALITY | no | 55 | JPEG quality |
| MEDIA_TTL_DAYS | no | 365 | Attachment retention period |
| MEDIA_UNATTACHED_TTL_HOURS | no | 24 | Unfinished-upload lifetime |
| EMOJI_MAX_COUNT | no | 1000 | Overall sticker count |
| EMOJI_USER_MAX_COUNT | no | 100 | Stickers per uploader; 0 disables limit |

Compose also uses POSTGRES_USER, POSTGRES_DB and POSTGRES_PASSWORD, which must match DATABASE_URL.

For the standalone installer, `.env.selfhost` is the Compose configuration source. Defaults: `MESSENGER_BIND=127.0.0.1`, `MESSENGER_PORT=8080`, `COOKIE_SECURE=false` (local HTTP); see [Deployment](DEPLOYMENT.md) for external HTTPS. Set installer environment variables `MESSENGER_PROJECT` (default `messenger-selfhost`) and `MESSENGER_ENV_FILE` (default `.env.selfhost`) to select a separate project or env file.

Generate independent secrets:

```bash
openssl rand -hex 32   # CRYPTO_KEY (64 hex)
openssl rand -hex 32   # JWT_SECRET (можно любую длинную случайную строку)
```

The CRYPTO_KEY requires exactly 64 hexadecimal characters; JWT_SECRET can be a long random string. Production also sets MEDIA_HOST_PATH to the host path mounted as /app/media.

## 5. Database

### Clean installation

```bash
python -m app.scripts.bootstrap_db
```

Creates tables from current models and stamps Alembic 48_rich_message_content in one transaction. Works only with an empty database or one already at 48_rich_message_content. Rejects a nonempty database of unknown revision.

### Existing database

Commands below are intended for development on an isolated database. For live installations follow [Deployment](DEPLOYMENT.md): consistent backup first and migrate from the verified new image while the old API is stopped.

```bash
python -m alembic upgrade head
```

alembic/env.py loads .env and obtains DATABASE_URL from the environment. Migrations never run automatically at application startup. For standalone updates use `bash install.sh update /path/to/backup`; external VPS scripts apply migrations separately.

### New migration

```bash
python -m alembic revision --autogenerate -m "короткое описание"
# проверьте сгенерированный файл
python -m alembic upgrade head
```

Review the autogenerated file before upgrading. Rules:

- Never edit already-applied migrations.
- Do not rewrite the historical chain.
- Verify upgrades and downgrades on a separate test copy. Downgrade may deliberately be refused when data exists (e.g. personal recovery codes in revision 38); never empty the production DB to force it.
- 08_drop_old_tables has an empty downgrade(), while 11_drop_nonce_tag removes columns.

## 6. Maintenance scripts

| Script | Purpose |
|---|---|
| `python -m app.scripts.bootstrap_db` | Initialize empty DB and administrator |
| `python -m app.scripts.cleanup_media` | One-off TTL cleanup (may remove old live attachments) |
| `python -m app.scripts.orphan_media` | Orphan audit; report only by default |
| `python -m app.scripts.reset_owner_password` | Interactive primary-administrator-only recovery and session revocation; not for ordinary QA |
| `python -m app.scripts.check_ready` | Check schema, key and dependencies before startup |

Use orphan_media in the API environment with the correct MEDIA_DIR and DB. Report mode runs without flags; --quarantine, --purge and --restore are documented in [Operations](OPERATIONS.md).

## 7. Structure and conventions

### Backend

- routers: HTTP/WS, validation, call service.
- services: transactions, locks, business rules and event publication.
- repositories: SQL, locks and queries.
- models: SQLAlchemy relationships use lazy="raise" so accidental N+1 fails rather than silently slowing down; explicitly use joinedload/selectinload.
- ws/notifier.py constructs typed chat events; services may also publish private profile/session notifications.
- ws/pubsub.py is the common Redis publication bridge.
- Chat mutations serialize under a chat row lock (ChatRepo.lock(chat_id)); account/recovery mutations use a separate user-row lock.
- Contact changes start with ContactRepository.lock_pair(a,b).
- Message/chat events are published after commit; session revocation follows its separate account-lock protocol.
- Files are removed only after commit (remove_files).

### Frontend

- services/api.js is the HTTP abstraction; avoid direct fetch in components.
- realtime/transport.js: transport; realtime/events.js: apply events; realtime/sync.js: recovery.
- Zustand state slices; avoid duplicating data in components.
- All interface text via tr() in i18n.js.
- CSS Modules, themes via data-theme and CSS variables.

## 8. Lint and style

- Frontend: npm run lint (ESLint), .prettierrc.
- Backend: no committed linter configuration; ruff is not a dependency. Install separately and use `ruff check --no-cache app tests examples`.
- No single Python style guide; follow existing conventions (black-like formatting, roughly 88-character lines).

## 9. Common problems

| Symptom | Cause | Action |
|---|---|---|
| Set POSTGRES_PASSWORD in .env | .env missing or password unset | Create .env using .env.example |
| Local HTTP requires COOKIE_SECURE=false | COOKIE_SECURE=true | Set false for local development |
| Nonempty DB of unknown revision | Bootstrap on existing DB | Inspect revision and test migrations on copy; use normal upgrade procedure |
| CRYPTO_KEY must be 32 bytes | Not 64 hex characters | Generate new key only on empty DB; restore original key for existing DB |
| All requests 401 | Expired access, refresh failed | Check cookies, COOKIE_SECURE, domain |
| Messages displayed as Base64 | Wrong CRYPTO_KEY or old data | Restore original key; never replace it on existing DB |
| Port occupied | Another process | Free ports 5432, 6379, 8000, 5173 |
| npm ci fails on peer deps | emoji-mart/React 19 conflict | Use --legacy-peer-deps |
| Slow image upload | Two processing threads per process | Increase workers rather than pool |

## 10. Git and ignored files

.gitignore excludes .env, *.key, *.pem, .venv, __pycache__, media/, app/media/, .idea, .vscode, .venv-tests. Never commit secrets or user media.

.dockerignore uses an allowlist for requirements, Alembic and app/, with additional exclusions for media, caches, keys, env and local docs assets. Backend image does not include tests, frontend or local backups.

## Preparing a rebrand

The public display brand lives in [frontend/src/branding.json](../../frontend/src/branding.json): `name`, PWA `short_name`, `wordmark`, description and local favicon/Apple/PWA icon paths. Messenger remains the default. Put new icon assets in `frontend/public` at the matching PNG sizes; use a new filename for changed assets to avoid a cached old icon.

After changing the configuration, run from the repository root:

```bash
python3 frontend/scripts/sync_branding.py
python3 frontend/scripts/sync_branding.py --check
```

The generator synchronizes the PWA manifest and Python API-title constant. Vite escapes the HTML title and icon references, and React uses the same JSON for login, About, admin and notifications. The independently built Docker contexts receive the correct metadata without changing a private webhook script. Build both components, verify /version.json, /manifest.json, OpenAPI, RU/EN UI, browser notifications and the installed PWA. Unit tests check generated metadata; the `branding` browser scenario works with any test brand.

Do not globally replace the word messenger: localStorage/draft keys, cookies, X-Messenger-* headers, UUID namespaces, WebSocket/service-worker events, PWA start URL/ID/scope, table/Redis/Docker names and volumes are compatibility identifiers. DNS, GitHub URL, TLS, Nginx and webhook changes are a separate operation after choosing a name. Browser sessions, local drafts and installed PWAs cannot automatically move to a new origin.
