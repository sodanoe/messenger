# messenger

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/README.ru.md) ([local](README.ru.md))

[Changelog (RU)](CHANGELOG.md) · [Roadmap](docs/en/ROADMAP.md)

A self-hosted messenger built with FastAPI and React: private and group chats, images and file sharing, reactions, replies, read receipts, and real-time message delivery.

> Messenger 1.0 is the first stable self-hosted web release for personal or team use. The technical release gates passed; extended team pilot and physical-device validation continue. Message text is encrypted on the server (AES-256-GCM), but this is **not** end-to-end encryption (E2EE): the server holds the key alongside the data.


## Screenshots

Real Messenger 1.3.2 browser screens from a fictional team workspace. The demo accounts, conversations, avatars and attachments are synthetic.

**Dark theme — channels, reactions, mentions, attachments and rich-text composer**

[![Dark workspace with a group conversation, reactions, an attachment and rich-text editor](docs/screenshots/workspace-dark.png)](docs/screenshots/workspace-dark.png)

| Light theme and image sharing | Threads and reactions |
| --- | --- |
| [![Light workspace and a shared design image](docs/screenshots/workspace-light.png)](docs/screenshots/workspace-light.png) | [![Thread with replies and emoji reactions alongside the main conversation](docs/screenshots/threads.png)](docs/screenshots/threads.png) |
| **Profile and navigation** | **Themes, accents and notifications** |
| [![Profile with avatar, status, settings and security menu](docs/screenshots/profile.png)](docs/screenshots/profile.png) | [![Appearance settings with three theme options and eight accent colors](docs/screenshots/appearance.png)](docs/screenshots/appearance.png) |
| **Mobile chat list** | **Mobile conversation** |
| [![Mobile layout with favorites, channels, groups and direct conversations](docs/screenshots/mobile-chats.png)](docs/screenshots/mobile-chats.png) | [![Mobile direct conversation with online presence, read receipts and reactions](docs/screenshots/mobile-conversation.png)](docs/screenshots/mobile-conversation.png) |

Select any screenshot to view it at full resolution.

## Features

**Chats and messages**
- Direct and group chats.
- Public and private team channels, a channel directory, self-service joining, and invitations.
- Text, images, access-controlled file attachments, and replies.
- Threads with their own history, attachments, drafts, and recovery after a root message is deleted.
- @mentions, username suggestions, and a separate mentions list with links to messages.
- Editing and deleting your own messages.
- Emoji reactions, including custom stickers.
- Clickable links and syntax-highlighted code blocks.
- Search through encrypted history in accessible chats and threads, with navigation to matching messages.
- Chat image galleries, attachment storage quotas, and cleanup when the last reference is removed.

**Delivery and synchronization**
- WebSocket and Redis Pub/Sub, supporting multiple API workers.
- Idempotent sending via `client_id` and retries after a failure.
- Catch-up after reconnecting via `/changes`.
- Read receipts and unread counts.
- Virtualized message history for large chats.

**Users**
- Registration with single-use invitation codes.
- User directory, search, blocking, and hiding conversations without losing history.
- Compact workspace layout with an independent color theme and quick conversation actions in the sidebar.
- Profile name, status, avatar, online presence, and last seen with a privacy setting.
- Change passwords; recover a forgotten password with a single-use code issued by the primary administrator, without SMTP; prepare personal offline backup codes, receive private recovery notices; view and revoke active sessions.

**Administration**
- Full-screen admin panel for invites, accounts, and sessions; the primary administrator can grant and remove delegated admin roles and issue recovery codes to ordinary users.
- Deactivate accounts without destroying conversation history.
- Separate bot accounts, scoped API tokens, incoming webhooks and signed outgoing webhooks (outgoing webhooks are disabled by default).
- New identical attachments from one account reuse a server-verified physical file, with independent message access and retention; old attachments stay unchanged. Browsers with WebCrypto can skip uploading identical, still-accessible originals from their own account.
- Storage and media dashboard: database and accounted attachment/avatar size, filesystem capacity and retention, image quality and dimensions, primary-admin upload limit within the installation ceiling.

**Interface**
- Responsive web client and PWA manifest, with a centralized [display brand configuration](docs/en/DEVELOPMENT.md#preparing-a-rebrand) independent of server/storage identity.
- Dark, light, and system themes.
- English and Russian languages.
- Browser notifications and sound while the web client is open and connected. **No new notifications arrive when the tab is closed or the browser is stopped:** server-side Web Push is not implemented. Messages and unread counts synchronize when the client reopens.

## Technology stack

| Layer | Technologies |
|---|---|
| Backend | Python 3.15, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic 2 |
| Database | PostgreSQL 19.0 |
| Cache and Pub/Sub | Redis 8.12.2 |
| Real-time delivery | WebSocket + Redis Pub/Sub |
| Authentication | JWT (HS256), refresh cookie, bcrypt |
| Encryption | AES-256-GCM (server-side) |
| Frontend | React 19, Vite 8, Zustand 5, CSS Modules |
| Media | Pillow, pillow-heif |
| Infrastructure | Docker, Docker Compose, Nginx |

## Architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS / WSS| N[Nginx]
    N -->|HTTP / WebSocket| A[FastAPI]
    A --> P[(PostgreSQL)]
    A --> R[(Redis)]
    A --> M[(Media directory)]
```

The backend is a modular monolith organized into `routers → services → repositories → models`. PostgreSQL is the source of truth; Redis handles Pub/Sub, presence, and sessions. See [Architecture](docs/en/ARCHITECTURE.md).

## Quick start

### Self-hosted installation

Requirements: Linux, Docker Engine, Compose v2, Bash, curl, and openssl. Python, Node.js, and Nginx are not required on the host.

```bash
git clone <repo-url>
cd messenger
bash install.sh
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080) and sign in as `admin` with the password you entered during installation. The installation listens on loopback by default. Rerunning the installer preserves keys and data. For maintenance, run `bash install.sh --help` (backup, restore, update). See [Deployment](docs/en/DEPLOYMENT.md) for HTTPS, backups, and networking.

### Local development

Requirements: Linux or macOS, Bash, Python 3.15, Node.js 26 LTS, npm, Docker, and Compose v2. Ports `5432`, `6379`, `8000`, and `5173` must be available.

```bash
git clone <repo-url>
cd messenger

# Creates .env with random keys, .venv, local PostgreSQL and Redis;
# initializes an empty database and prompts for an administrator password.
bash setup_local.sh
```

In a second terminal, start the frontend:

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173) and sign in as the administrator (default: `admin`). Interactive API v1 documentation is available at [http://127.0.0.1:8000/api/v1/docs](http://127.0.0.1:8000/api/v1/docs). Create an invite in the admin panel to register a second user.

**Existing installations:** do not run the new Compose definitions over a PostgreSQL 16 / Redis 7 project. Create a verified logical backup with the previous release, then restore into a fresh isolated project. Old volumes must be retained for rollback.

If PostgreSQL 19.0 and Redis 8.12.2 are already running locally, configure `.env` using `.env.example`, then run:

```bash
bash setup_local.sh --existing-services
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | — | PostgreSQL URL using the `postgresql+asyncpg` driver |
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD` | — | Database container settings; must match `DATABASE_URL` |
| `REDIS_URL` | `redis://localhost:6379` | Redis for sessions, Pub/Sub, and presence |
| `JWT_SECRET` | — | JWT signing key |
| `JWT_EXPIRE_MINUTES` | `15` | Access token lifetime in minutes |
| `COOKIE_SECURE` | `true` | Set to `false` only for local HTTP |
| `CRYPTO_KEY` | — | 64 hexadecimal characters (32 bytes) for AES-256-GCM |
| `ADMIN_USERNAME` | `admin` | Primary administrator username |
| `MESSAGE_WRITE_LIMIT_PER_MINUTE` | `300` | Shared per-account rate limit for message modifications |
| `OUTGOING_WEBHOOK_ALLOWED_HOSTS` | empty | Exact allowed public HTTPS hosts; empty disables outgoing webhooks |
| `MEDIA_DIR` | `/app/media` | Media directory (`./media` locally) |
| `MEDIA_MAX_UPLOAD_MB` | `20` | Maximum upload size |
| `MEDIA_STORAGE_LIMIT_MB` | `2048` | Media storage limit |
| `MEDIA_USER_LIMIT_MB` | `0` | Per-user attachment quota in MiB; 0 disables the check |
| `MEDIA_MIN_FREE_MB` | `128` | Free disk space reserve for new uploads, in MiB |
| `MEDIA_MAX_SIZE` | `1024` | Maximum image dimension in pixels |
| `MEDIA_COLORS` | `64` | Legacy palette parameter; currently unused |
| `MEDIA_QUALITY` | `55` | JPEG quality |
| `MEDIA_TTL_DAYS` | `365` | Attachment retention period in days |
| `MEDIA_UNATTACHED_TTL_HOURS` | `24` | Unattached upload lifetime in hours |
| `EMOJI_MAX_COUNT` | `1000` | Total sticker limit |
| `EMOJI_USER_MAX_COUNT` | `100` | Per-user sticker limit; 0 disables the limit |

See [Development](docs/en/DEVELOPMENT.md) for all configuration variables and guidance.

## Production

For a new standalone installation, use `install.sh`. The interface listens on loopback by default; configure HTTPS for remote access. The existing VPS topology uses `docker-compose.prod.yml` and the `deploy/nginx_vps.conf` template. See [Deployment](docs/en/DEPLOYMENT.md) for installation, migrations, backup and restore, and limitations.

Before upgrading, make a consistent database and media backup, verify the new image, and apply migrations from that image before starting the new API. If an upgrade fails after a migration attempt, do not restart the old API against a potentially changed schema.

## Tests

Quick local checks without a running API:

```bash
source .venv/bin/activate
python -m pip install -r requirements-test.txt
python -m pytest -q tests/unit
node --experimental-vm-modules --test tests/client/*.test.mjs
(cd frontend && npm run lint && npm run build)
```

Integration and browser tests may create and delete data. Run them **only** on a separate disposable test stack with its own PostgreSQL, Redis, ports, credentials, and media directory, never against a working installation. See [Testing](docs/en/TESTING.md) to set up the test stack and verify two concurrent API workers.

## Project structure

```text
├── app/                    # Backend
│   ├── core/               # Configuration, DB, JWT, Redis
│   ├── crypto/             # AES-256-GCM
│   ├── models/             # SQLAlchemy models
│   ├── repositories/       # Data access
│   ├── services/           # Business logic
│   ├── routers/            # HTTP and WebSocket endpoints
│   ├── schemas/            # Pydantic schemas
│   ├── scripts/            # Bootstrap and maintenance
│   └── ws/                 # WebSocket manager and Redis Pub/Sub
├── alembic/                # PostgreSQL migrations
├── deploy/                 # VPS template, health check, standalone tooling
│   └── selfhost/           # Compose and install/backup/restore/update
├── frontend/               # React client
│   └── src/
│       ├── components/     # ChatWindow, Sidebar, MessageItem, panels
│       ├── hooks/          # WebSocket, media uploads, notifications
│       ├── pages/          # ChatPage, LoginPage
│       ├── realtime/       # Transport, events, sync
│       ├── services/       # API client
│       ├── store/          # Zustand state slices
│       └── utils/          # Message formatting
├── docs/                   # Documentation
├── examples/               # API client examples
├── tests/                  # Unit, integration, client, browser, ops, support
├── install.sh              # Install, backup, restore, update
├── setup_local.sh          # Local development
├── Dockerfile              # Multi-stage backend image
├── docker-compose.yml      # Local development: PostgreSQL and Redis
└── docker-compose.prod.yml # Existing VPS stack (without SPA)
```

## Documentation

English guides are linked where available; the Russian originals remain accessible from each language switch. Untranslated historical/technical documents are marked below. HTTP API v1 also provides interactive OpenAPI documentation.

- [Architecture](docs/en/ARCHITECTURE.md): components, data flows, and consistency model.
- [Data model](docs/en/DATA_MODEL.md): tables, constraints, Redis keys, and migrations.
- [HTTP API and WebSocket](docs/en/API.md): v1, endpoints, events, and errors.
- [External client examples](examples/README.en.md): human user, bot, and incoming webhook using Python's standard library.
- [Roadmap](docs/en/ROADMAP.md): development direction and milestones after 1.0.
- [1.0 technical audit (RU)](docs/AUDIT_1.0.md): verified fixes, evidence and operational follow-ups.
- [Security](docs/en/SECURITY.md): authentication, authorization, encryption, and limitations.
- [Development](docs/en/DEVELOPMENT.md): local setup, configuration, and conventions.
- [Testing](docs/en/TESTING.md): suites and disposable test stack.
- [Deployment](docs/en/DEPLOYMENT.md): production, Nginx, migrations, and backup.
- [Operations](docs/en/OPERATIONS.md): media, cleanup, and troubleshooting.
- [Architecture decisions (RU)](docs/DECISIONS.md): ADRs and consequences.

To maintain the bilingual guides, review both versions when changing a translated document, then run `python3 docs/check_translations.py --refresh` followed by `python3 docs/check_translations.py`.

## Security

- Passwords are hashed with bcrypt; access tokens have a default lifetime of 15 minutes; refresh tokens use an HttpOnly cookie.
- Sessions can be revoked. Signing out ends the current session; changing or recovering a password invalidates all devices. In the application, only the primary administrator can issue a single-use recovery code for an ordinary user. Users (except the primary administrator) can create five personal backup codes, valid for one year, using their current password; any successfully used code revokes the batch and all sessions. The primary administrator's account is recovered using an interactive server-side tool.
- Message text is encrypted on the server with AES-256-GCM. This protects against reading a database dump without the key, but it is not E2EE.
- Private media and files are served after authorization checks. Images are re-encoded with Pillow; other file attachments are delivered for download.
- Login is limited to five attempts a minute per IP/username pair, with additional overall IP and account limits.

See [Security](docs/en/SECURITY.md) for known limitations and recommendations before a public launch.

## License

Project code is available under the [MIT License](LICENSE), copyright Sergey Nogin (sodanoe) and contributors. Third-party components retain their own licenses; see [Third-party notices](THIRD_PARTY_NOTICES.md).
