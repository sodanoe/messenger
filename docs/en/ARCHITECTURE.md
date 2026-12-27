# Architecture

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/ARCHITECTURE.md) ([local](../ARCHITECTURE.md))

This document describes the messenger architecture in the current code rather than a target design; see [DECISIONS.md (Russian)](../DECISIONS.md) for accepted decisions and their trade-offs.

## 1. Purpose and boundaries

Messenger is a self-hosted web messenger for personal or team use, deployed on one server with owner-controlled PostgreSQL, Redis and media storage.

- **Backend:** FastAPI modular monolith, providing HTTP API, WebSocket, background jobs and media processing.
- **Frontend:** React SPA communicating over HTTP and WebSocket; media uses the same Bearer token.
- **Storage:** PostgreSQL (source of truth), Redis (Pub/Sub, presence, sessions and auxiliary keys), local media files.
- **External dependencies:** Nginx, Docker, PostgreSQL and Redis. No third-party SaaS is needed for normal operation. Outgoing HTTPS webhooks are disabled by default and enabled only through an explicit allowlist.

The system does **not** provide E2EE (server holds the key), server-side Web Push when browser is closed, email recovery (recovery without SMTP and optional TOTP are implemented), object storage or application-level media encryption at rest, full multi-tenancy or billing. Management of users and server roles is implemented.

## 2. Overview

```mermaid
flowchart LR
    subgraph Client
        SPA[React SPA]
    end

    subgraph Edge
        NG[Nginx<br/>TLS, статика, прокси]
    end

    subgraph Backend
        API[FastAPI<br/>HTTP API]
        WS[WebSocket endpoint]
        BG[Фоновые задачи<br/>Pub/Sub listener, cleanup]
    end

    PG[(PostgreSQL 19.0)]
    RD[(Redis 8.12.2)]
    FS[(Каталог медиа)]

    SPA -->|HTTPS / WSS| NG
    NG -->|HTTP| API
    NG -->|WebSocket| WS
    API --> PG
    API --> RD
    API --> FS
    WS --> RD
    BG --> RD
    BG --> PG
```

The public HTTP/WS API is mounted at `/api/v1`; old root routes remain for compatibility. Production Nginx terminates TLS, serves SPA and proxies HTTP API, WS and protected media. Templates: `deploy/nginx_vps.conf` and standalone `frontend/nginx.selfhost.conf`; see [Deployment](DEPLOYMENT.md).

### Components

| Component | Technologies | Responsibilities |
|---|---|---|
| React SPA | React 19, Vite, Zustand | UI, chat state/history, realtime client |
| FastAPI | Python 3.15 | HTTP API, validation, authorization, WS |
| Services | Python | Business logic, transactions, publishing events |
| Repositories | SQLAlchemy async | PostgreSQL, locks and queries |
| PostgreSQL 19.0 | — | Users, chats, messages, reactions, delivery, read state |
| Redis 8.12.2 | — | Pub/Sub, presence, sessions, offline inbox, media settings |
| Media directory | Filesystem | Processed images, file attachments, avatars, stickers |
| Nginx | — | TLS, static SPA, HTTP/WS proxy, request body limit |

## 3. Backend

### 3.1 Layers

```text
routers/      HTTP/WebSocket endpoints, тонкая обёртка
services/     бизнес-логика и транзакции
repositories/ SQL и доступ к данным
models/       SQLAlchemy-модели
schemas/      Pydantic-схемы запросов и ответов
crypto/       AES-256-GCM
ws/           WebSocket-менеджер, Pub/Sub, presence, notifier
core/         конфигурация, БД, JWT, Redis, зависимости
scripts/      bootstrap БД, очистка и аудит медиа
```

Dependency direction: `routers → services → repositories → models`. Services do not import the HTTP layer; repositories focus on data access, not business policy. `ws/notifier.py` constructs typed chat events; services may publish separate private profile/session events. `ws/pubsub.py` is the shared Redis publication bridge.

### 3.2 Request lifecycle

1. FastAPI accepts a request and validates its Pydantic schema.
2. For authenticated human requests, `get_current_user` checks JWT claims sub/sid, verifies Redis session via session_active, and current database account state. Server roles, bot tokens and webhook keys use separate dependencies; public routes do not need a user JWT.
3. Router creates a service with an async DB session.
4. Service acquires row/advisory locks if necessary, makes changes and commits.
5. For messages/chat state changes, the service publishes a WS event via ChatNotifier after commit. This does not replace the record or delivery version. Session revocation during password recovery follows its separate account-lock protocol.
6. Router returns a response. Files are only removed after confirmed database commit.

### 3.3 Background work

Application lifespan starts:

- Redis Pub/Sub listener: subscribes to `ws:events:v2`, forwards events to local WS manager in each worker, broadcasts resync_required to local connections on reconnect.
- Hourly media cleanup: expires attachments older than MEDIA_TTL_DAYS, unattached uploads older than MEDIA_UNATTACHED_TTL_HOURS, and deleted messages without live references. Message/chat deletion frees files immediately after commit if no other live reference remains. Upload quota checking and cleanup share a PostgreSQL transaction advisory lock.
- Outgoing webhook worker: only when OUTGOING_WEBHOOK_ALLOWED_HOSTS is nonempty. Queue in PostgreSQL, signs and sends to permitted HTTPS recipients with bounded delivery attempts/lifetime.

Shutdown cancels the tasks and closes Redis connections.

## 4. Frontend

### 4.1 Structure

```text
src/
├── App.jsx                 # Точка входа, восстановление сессии
├── pages/                  # LoginPage, ChatPage
├── components/
│   ├── ChatWindow/         # Лента, ввод, сообщения, поиск
│   ├── Sidebar/            # Список чатов, профиль, настройки
│   └── RightPanel/         # Контакт и информация о группе
├── services/               # API-клиент и методы
├── realtime/               # transport, events, sync
├── store/                  # Zustand-срезы
├── hooks/                  # WebSocket, медиа, уведомления
├── utils/                  # Разметка сообщений
└── i18n.js                 # Русский/английский
```

### 4.2 API client and session

`services/api.js` wraps fetch: adds Bearer access token and credentials: include; on 401 refreshes once and retries; checks sessionVersion so old-session responses cannot be applied; synchronizes logout via storage; returns Blob for /media/* so protected images use Bearer rather than img src.

Access token is in localStorage (msng_token). Refresh uses an HttpOnly SameSite=Strict cookie scoped to /api/v1/auth (v1) or /auth (legacy). This protects refresh from script access, but access token remains exposed to XSS.

### 4.3 State

| Slice | Contains |
|---|---|
| `authSlice` | Token, profile, rights, session version, online IDs |
| `chatSlice` | Chat list, current chat, unread |
| `messageSlice` | Messages, syncCursor, deleted IDs, reply |
| `composerSlice` | Drafts, retry state, stickers, reply |

Since 0.9.28, text drafts are stored in localStorage per account, chat or thread. They are restored only after /users/me verification, written with delay and flushed on pagehide, removed after send/logout/access loss. Incomplete attachments, Blob URLs, quotes and retries are not persisted; drafts do not sync across devices. `emptyChat` describes state reset on chat change/logout.

### 4.4 Realtime client

| Module | Responsibility |
|---|---|
| `realtime/transport.js` | WS tickets, connection, heartbeat, reconnect/backoff |
| `realtime/events.js` | Apply events to store |
| `realtime/sync.js` | Load chat list, recover history with /changes |

Client sends text ping:sync every 20 seconds; server replies {"type":"pong"} and renews presence. No pong within 10 seconds triggers reconnect. Disconnect calls sync.pause(), reconnect sync.refresh().

### 4.5 Media and notifications

- PrivateImage fetches with api() and creates an object URL; token is never in the URL.
- useMediaUpload handles selection, drag-and-drop and clipboard.
- useNotifications requests Permission, shows browser notifications, plays sound and flashes title. notification_level and notifications_muted are personal, synchronized via API/private WS events; local preferences import only if server value is null. Unread counts are independent. Notifications arrive while a connected tab is open (including hidden tabs), not via server-side Web Push in a completely closed browser.
- public/sw.js handles notification clicks, delivering validated numeric IDs with acknowledgement to a current tab without reload, or opens /#message/chat_id/message_id. Application uses the protected locator and rechecks membership including after login. No arbitrary URL or token is sent. No app offline caching or server Web Push.

### 4.6 Deferred screens and paginated requests

Administration opens a separate full-screen workspace with its own navigation without unmounting current chat. Background is inert; closing restores focus, losing role closes workspace. Successful message-link navigation closes admin UI. Local adminWorkspaceOpen resets on role revocation/logout, prevents automatic read receipts for hidden chat/thread while keeping incoming notifications, and resumes ordinary visible-message reading on return.

Admin, release notes, active sessions, blocked users and Prism highlighting are dynamically imported. DeferredBoundary and Suspense keep the chat usable during slow loads or unavailable old chunks: code remains readable/copyable, panels offer manual recovery. Loading errors trigger /version.json check. services/appReload.js does not interrupt active sending and flushes drafts before a confirmed manual reload; there is no automatic reload.

usePagedApiList ties data/errors to request generation (path, refresh version, cursor fields). Changing search/filter immediately hides old pages and cancels requests; late pages cannot merge into new results. Incoming and outgoing webhook screens share useWebhookChatPicker, WebhookChatPicker and IntegrationFields for validity/status. Server ACL and constraints remain authoritative.

## 5. Key flows

### 5.1 Authentication and sessions

```mermaid
sequenceDiagram
    participant C as Клиент
    participant A as FastAPI
    participant R as Redis
    participant P as PostgreSQL

    C->>A: POST /auth/login
    A->>R: Rate limit IP/account/pair
    A->>P: SELECT users ... FOR SHARE
    A->>A: bcrypt.checkpw
    A->>R: SET refresh:{uid}:{jti} = generation EX 30d
    A-->>C: access_token + Set-Cookie refresh_token
```

Access token is HS256, sub, exp, type=access, sid (refresh token jti), application default lifetime is 15 minutes; the production Compose template sets 60 minutes. Refresh token HS256, sub, exp, type=refresh, jti, lasts 30 days in HttpOnly cookie. Redis stores refresh:{user_id}:{jti} with session:version:{user_id}; session_active checks marker and generation. /auth/refresh returns a fresh access token with unchanged sid, does not rotate refresh. /auth/logout deletes marker and publishes revoke with sid; revoke_all changes generation and publishes revoke without sid, closing all user connections. WS starts with a one-time ticket from POST /auth/ws/ticket (30 seconds, GETDEL on connection) rather than JWT in URL.

#### Server roles and account recovery

ADMIN_USERNAME identifies the protected primary administrator. Only the primary grants/removes users.is_admin delegation, issues temporary recovery codes to active ordinary accounts, and removes completed invitations. Group/channel roles are independent. Deactivation revokes user sessions without deleting history.

In 0.9.47, temporary codes are issued by the primary after password/session reauthentication, stored as digests in Redis with a 15-minute TTL; recipient gets private notification and a durable timestamp, and can cancel the code. In 0.9.48 the personal mechanism uses PostgreSQL: five SHA-256 digests valid for one year, issue/revoke with current password and active session, successful use of one code changes the password, invalidates the entire batch, and revokes all sessions. The primary recovers only via interactive server-side utility; delegated administrators may prepare personal codes in advance. Mutations use user-row locks and recheck role/activity; password, role or activity changes invalidate the personal batch. A restored copy does not inherit codes; ordinary updates preserve them. See [Security](SECURITY.md).

### 5.2 Sending messages

```mermaid
sequenceDiagram
    participant C as Клиент
    participant S as MessageService
    participant P as PostgreSQL
    participant N as ChatNotifier
    participant R as Redis

    C->>S: POST /chats/{id}/messages
    S->>P: SELECT chats ... FOR UPDATE
    S->>P: проверка участника и контактов
    S->>P: поиск по client_id (идемпотентность)
    S->>S: AES-256-GCM encrypt
    S->>P: INSERT chat_messages
    S->>P: INSERT message_delivery (version)
    S->>P: UPDATE unread / read tracking
    S->>P: COMMIT
    S->>N: new_message
    N->>R: PUBLISH ws:events:v2
    S-->>C: 201 MessageResponse
```

1. Write lock on chat until commit serializes mutations within one chat.
2. Verify membership; direct chat additionally requires accepted sender contact and no blocking in either direction.
3. If client_id exists, look up previous send. Matching content returns the same message (deduplicated: true), different content returns 409, deleted prior message 410.
4. Encrypt text before publish; Markdown stores content_encrypted, rich-v1 encrypted projection and separate rich_content_encrypted within the same transaction.
5. message_delivery.version is a global BIGSERIAL PostgreSQL sequence, assigned on each message mutation. Within one chat versions are monotonic but not contiguous.
6. Publish event only after commit.

### 5.3 History and synchronization

- GET /chats/{id}/messages normally returns up to 50 by default (legacy fetches 51 for next_cursor); rich payload budget may shorten page. next_cursor is authoritative, sync_cursor is delivery head at initial request.
- GET /chats/{id}/changes?after=<version>&through=<version> returns messages, deleted_ids, has_more, sync_cursor, through.
- after above current head or through outside valid range returns 409, requiring a full history snapshot.
- Client applies changes by change_version, discards stale versions, hides quotes of deleted messages.
- sync_cursor is captured before page read, so races with new writes are covered by WS or /changes.

### 5.4 Editing, deletion, reactions

Soft deletion sets is_deleted=true, preserving the row and delivery record. message_deleted removes it from client view and hides deleted quotes. Editing re-encrypts content and updates message_delivery.version; message_edited carries new plaintext over transport. Reactions unique by message_id, user_id, emoji; repeated adds idempotent, :shortcode: resolves custom sticker. All three actions lock chat, commit, then publish.

### 5.4.1 Rich-v1: two representations, one delivery flow

New human v1 send/direct/edit uses **explicit** rich routes and backend capability; `RICH_V1_WRITE_ENABLED` off by default. Old Markdown endpoints/drafts/bytes/parser remain unchanged. ProseMirror visual mode edits canonical blocks/runs/marks, draft and retry snapshot separate from source Markdown; unsupported server, stale CAS or failure never rewrites doc into Markdown or silently sends attachment without text. Old client receives plain projection at API boundary and may visually interpret literal punctuation as Markdown; new rich renderer uses fixed tags, safe links and literal fallback. Text copy is projection, not serialized HTML/Markdown.

Since 1.3.2, an empty new chat or thread composer opens RichComposer only after a positive write-capability check and account-draft initialization. Typed shortcuts apply only to new input, with local undo; pasted text, recovered drafts and existing messages keep their original representation. Legacy and rich drafts remain independent. A capability change cannot implicitly convert or resurrect a sent or cleared draft.

In DB, rich-row `content_encrypted` is server-derived plain projection for existing scalar preview/search/integrations, `rich_content_encrypted` separate canonical AES-GCM doc. Both ciphertexts/format, delivery and ACL remain in one chat-locked transaction; publish only after commit. Rich CAS binds identity/format/exact ciphertexts, not reaction version; actual mark-only edit rotates both ciphertexts and delivery version. Old edit rich / rich edit Markdown — 409. WS full live/edit/replay and HTTP full reads add doc, marker, revision and server-derived `rich_mentions` only to rich rows, quote projection+marker without nested doc. Frontend merges content/format/doc/revision/mentions atomically by content version, stale history/reaction cannot replace newer edit; `/changes` authoritative. Safe full read verifies canonical/projection integrity; corrupt item generic unavailable marker without CAS. Storage and API details: [DATA_MODEL](DATA_MODEL.md), [API](API.md).

Full payload budget at most 8 rich docs/HTTP response; SQL admission bounds history/thread before fetching full ciphertext, root reserves slot, directory root+last reply atomic pair. `/changes` admits exact ascending delivery-version prefix with tombstones and stable `through`; short page not EOF, continue by cursor/has_more. Scalar readers defer rich ciphertext. Offline inbox remains ID list (up to50 per drain), authorized chunks up to8 with DB session released before paced replay; egress checks session per frame. Pending rich frames (including in-flight) ≤8 per socket, total queue100; overflow closes connection, durable sync recovers state. Size/retention do not change ACK/ACL semantics or introduce new durable transport.

### 5.5 Read and unread

Read position stored in chat_members.last_read_message_id (migration 14_read_positions). POST /chats/{id}/read uses through=max(previous,message_id), returns has_unread and read_through. On mutual direct contacts, peer receives messages_read; group receives chat_read only to self. Before first explicit group receipt, Redis chat:reads:{chat_id} start is lower bound (messages created before join count as read). Chat-list unread from last_incoming_id and read_through, plus contacts.has_unread for direct chats.

### 5.6 Realtime and presence

```mermaid
sequenceDiagram
    participant C as Клиент
    participant A as FastAPI
    participant R as Redis
    participant M as ConnectionManager

    C->>A: POST /auth/ws/ticket
    A->>R: SET ws:ticket:{t} uid:sid EX 30
    A-->>C: ticket
    C->>A: WS /ws?ticket=t
    A->>R: GETDEL ws:ticket:{t}
    A->>R: session_active
    A->>M: connect + drain_inbox
    loop каждые 20с
        C->>A: ping:sync
        A->>R: ZADD ws:online:{uid}
        A-->>C: pong
    end
```

Presence is device leases in ZSET ws:online:{user_id} with 45-second expiration; online_ids filters expired entries. On connect, client receives contacts_online if applicable; Redis offline inbox retains up to 50 new_message IDs for five minutes. Draining rechecks current membership and message deletion. Each connection has its own outbound queue up to 100 messages; slow clients are disconnected. Pub/Sub reconnect triggers resync_required and sync.refresh().

### 5.7 Media

1. POST /media/upload checks size (MEDIA_MAX_UPLOAD_MB) and MIME signature.
2. Pillow in a separate two-thread pool decodes images, applies EXIF orientation, compresses/re-encodes: static to JPEG (MEDIA_MAX_SIZE, MEDIA_QUALITY); GIF to animated GIF under 500 frame/50 MP limits; HEIC/HEIF to JPEG via pillow-heif; avatars 512 px quality 85.
3. Server SHA-256 of original bytes plus transform profile identify a reusable blob within one owner; known images skip re-encoding. New physical files are saved in MEDIA_DIR/blobs/YYYY/MM/DD/<uuid>.<ext>. Each logical row receives its own URL, name and lifetime; legacy physical paths remain unchanged.
4. /media/{path} validates extension and permissions (see [Security](SECURITY.md)); Cache-Control: private, no-store. Ordinary file attachments including video pass permitted-type checks and are stored without transcoding.
5. Reject quota excess. TTL may expire an old live attachment; remove physical file only after commit. The global quota is physical and per-user quota logical. A physical blob is deleted only after its last reference under row lock. Client preflight (0.9.52) hashes original bytes using WebCrypto on HTTPS/localhost and checks only accessible uploads owned by the account. A hit creates a new logical attachment. A miss or missing WebCrypto uses ordinary server-validated upload. Video transcoding is planned separately.

### 5.8 Contacts and groups

The web client presents user directory rather than an address book. Viewing a profile creates nothing; Write opens a local draft. First send atomically creates dialogue, relation and message. Contacts are two directional rows; adding creates accepted both ways without separate approval. Pair changes use pg_advisory_xact_lock with consistent key order to avoid A→B/B→A deadlocks. Blocking is independent user_blocks direction plus legacy marker compatibility. Does not create contact/chat; send/search/presence check both directions, only initiator unblocks.

Ordinary group's creator becomes admin; admin can grant/removes others, last admin cannot be demoted/deleted. With another admin, members can leave without removing history; membership/roles use a chat lock. Channels additionally protect their owner. Deleting the last group administrator account is forbidden: affected chat locks ordered by ID precede the user lock. Group deletion admin-only; either direct-chat participant can hide the conversation only for themselves without deleting shared history.

### 5.9 Channels, personal collections, search and integrations

- Public/private channel membership and roles are independent of server role. Threads have separate read positions, subscriptions and unread state. Saved messages are private collections rechecking source access; pins are chat-bound with proper rights.
- Search covers encrypted history in accessible chats/threads, with filters and cursor. SearchService decrypts bounded batches (up to 250 candidates), no plaintext index, rechecks access before disclosing results.
- Separate machine users use scoped API v1 Bearer tokens. Fixed-chat incoming webhooks accept simple JSON text; optional event_id enables idempotence. Outgoing webhooks use ID-only PostgreSQL queue, limited retries, ACL checks, HMAC; signing key encrypted with server secret; disabled without allowlist.
- New restored stacks do not inherit sessions or machine credentials, outgoing queue cancelled and allowlist emptied. Personal recovery codes (0.9.48) are also revoked in the copy; ordinary updates preserve them. See [Deployment](DEPLOYMENT.md).

## 6. Consistency model

| Aspect | Solution |
|---|---|
| Source of truth | PostgreSQL |
| Chat write order | SELECT ... FOR UPDATE on chats row until commit |
| Change order | message_delivery.version (global sequence) |
| Send idempotence | UNIQUE (chat_id, sender_id, client_id) |
| Missing events | Offline inbox plus versioned /changes |
| Deletion | Soft; row and delivery version remain |
| Read position | chat_members.last_read_message_id and Redis for groups |
| Files | Remove only after confirmed commit |
| Notifications | Publish after commit; Pub/Sub best effort; may be missing or duplicate; client deduplicates by id/change_version and syncs persistent state |

Global versions are not contiguous within a chat: concurrent changes to different chats cause gaps. Client compares versions only within a particular chat.

## 7. Scaling

API workers keep sessions/presence in Redis and sockets in each worker's local manager. Multiple Uvicorn workers may share PostgreSQL/Redis. Pub/Sub distributes event to all workers; each delivers only to local connections. Workers share media path: VPS uses bind mount, standalone named volume; multiple hosts require shared filesystem or object storage, currently unimplemented. Image processing limited to two threads per process; upload reads into RAM up to configured limit, so raising the ceiling requires controls for memory/concurrency. Advisory lock serializes media cleanup.

## 8. Failures and degradation

| Failure | Behaviour |
|---|---|
| Redis unavailable | Sign-in/refresh fail, Pub/Sub unavailable, media settings fall back to config, presence/offline inbox unavailable |
| PostgreSQL unavailable | Requests fail; initial key check requires DB; readiness fails |
| Pub/Sub loss | Listener reconnects with five-second delay and broadcasts resync_required |
| Slow WS client | Send queue overflows and connection closes |
| Decrypt failure | async_decrypt_safe returns unavailable marker and logs error type |
| File removal failure | Logged after DB commit; later scheduled cleanup will not find the record; orphan report can identify remaining files |
| Insufficient disk | Reserve check rejects upload with 507 |

## 9. Observability

Standard logging covers WS start/stop, Pub/Sub reconnect, publication errors, media cleanup. On publish failure of new message, server attempts resync_required twice without message content; PostgreSQL is synchronization source. Process failure before publication is compensated by periodic sync of active clients; delivery of every notification is not guaranteed. test_resource_health.py checks no Redis busy loop while idle. Monitor /health/live and /health/ready on API port.

## 10. Known limitations

- Server-side encryption; keys and database are on server; database dump without key is unreadable, server compromise exposes history.
- Access token in localStorage is JS-readable; XSS remains a risk. Nginx templates include CSP and other headers; actual external private VPS configuration must be checked separately.
- Public raster stickers accessible anonymously; uploader/admin may delete, unknown-owner legacy assets admin-managed.
- The full-screen admin panel includes image processing settings, storage diagnostics and the restricted primary-administrator audit log.
- Search is restricted to accessible history; bounded decryption without full-text index.
- No push notifications when tab closed, no service-worker offline caching.
- No general database message TTL; history grows. Attachment TTL and quota apply.
- Cross-account filesystem deduplication, video transcoding, WebAuthn and email recovery are not implemented. See [Roadmap (Russian)](../ROADMAP.md).
- No CORS; frontend/API require same origin (or appropriate separate proxy configuration).
- Login rate limit counts all attempts including successful ones, depends on trusted X-Forwarded-For settings.
- Migrations are not applied automatically on deploy.
- Unused react-router-dom, three, @react-three/* removed from manifests/lock; navigation uses Zustand/React.

## 11. Code map

| File | Responsibility |
|---|---|
| `app/main.py` | Application, lifespan, router wiring, public emojis |
| `app/core/config.py` | Pydantic Settings and environment |
| `app/core/deps.py` | get_current_user, get_admin_user, get_primary_admin |
| `app/core/jwt.py` | Create/validate access and refresh JWT |
| `app/services/auth_service.py` | Register, login, password change, invites, rate limit |
| `app/services/password_recovery_service.py` | Temporary/personal account recovery, revoke sessions |
| `app/repositories/recovery_code_repo.py` | Personal code digests/expiry (0.9.48) |
| `app/services/token_service.py` | Refresh, logout, WS ticket, revoke |
| `app/services/message_service.py` | Send/history/changes/read/edit/delete |
| `app/services/chat_service.py` | Chat list, create/delete, group avatars |
| `app/services/media_service.py` | Image processing and cleanup |
| `app/services/contact_service.py` | Internal relations, blocking, compatibility |
| `app/services/user_directory.py` | Directory/search excluding blocking |
| `app/services/member_service.py` | Group membership |
| `app/ws/manager.py` | Local connections and outbound queues |
| `app/ws/pubsub.py` | ws:events:v2, offline inbox, listener |
| `app/ws/session.py` | WS lifecycle: presence, heartbeat, contacts |
| `app/ws/notifier.py` | Typed WS events |
| `app/repositories/chat/delivery_repo.py` | Delivery versions and idempotence |
| `app/models/` | PostgreSQL tables |
| `app/scripts/bootstrap_db.py` | Initialize empty DB and administrator |
| `app/scripts/orphan_media.py` | Audit and quarantine orphan files |
| `frontend/src/realtime/` | Transport, events, synchronization |
| `frontend/src/store/` | Zustand slices |
| `frontend/src/services/api.js` | API client and refresh |

### Service boundaries after 0.9 review

- image_processing.py owns a bounded shared CPU pool and image transform, not DB. Media/avatar/emoji services use public functions.
- media_access_repo.py constructs authorization queries; media_access_service.py checks path and ACL and exits DB transaction before file transmission; router handles transport/headers.
- message_renderer.py serializes authorized history/thread/change batches; reaction_presenter.py uses one JOIN and one schema for history and WS.
- Client Sidebar handles navigation; row context actions use the shared ActionMenu and the same favorite, visibility, notification and unread services as the open chat. SearchPanel history and user directory; GroupInfoModal member picker shares directory hook; ProfilePanel profile/preferences. Message operations unified for DM, group and channel (services/messages.js), as are reactions/sticker list. Gallery avoids unseen Blob downloads, and thread events respect their root.
