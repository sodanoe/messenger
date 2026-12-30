# Security

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/SECURITY.md) ([local](../SECURITY.md))

This document describes safeguards and known limitations of the current code. The [0.9 audit](../AUDIT_0.9.md) and [1.0 audit](../AUDIT_1.0.md) are historical results, not a substitute for current risk assessment or independent review.

## 1. Threat model

| Asset | Risk | Safeguards |
|---|---|---|
| Passwords | Stolen DB, brute force | bcrypt, sign-in rate limiting |
| Access token | XSS, browser theft | Bounded lifetime (15-minute application default; 60 minutes in the production Compose template), Bearer header |
| Refresh token | XSS, CSRF | HttpOnly, SameSite=Strict, Path=/api/v1/auth (v1), Path=/auth (legacy), Secure in production |
| Message history | Database or backup disclosure | Server-side AES-256-GCM (not E2EE) |
| Media | Unauthorized access | Authorization on every request, image reprocessing |
| Server | Upload-based RCE, traversal | MIME sniffing, Pillow, extension allowlist, path validation |
| Availability | Brute force, full disk | Rate limiting, quotas, media cleanup |

Out of scope: deliberate compromise with root access, compromise of server environment secrets (`DATABASE_URL`, `JWT_SECRET`, `CRYPTO_KEY`), and malicious infrastructure operators controlling the database and keys. These are not protections against a compromised server.

## 2. Authentication

### Passwords

- Stored using bcrypt (`bcrypt.hashpw`, `gensalt()`).
- At least 12 Unicode characters and no more than 72 UTF-8 bytes (bcrypt limit). Passwords outside these limits are rejected with 422. The rule applies only to newly selected passwords; existing passwords continue to work without a forced reset. Whitespace is preserved and normalization is not applied.
- Changing a password requires the old password and revokes all sessions (`revoke_all`). Before current-password verification or locking the account row, shared limits apply across workers: five requests per 15 minutes per account and 30 requests per minute per IP, including successful requests.
- Recovery without SMTP is described below; email verification is not implemented.

### Account recovery without SMTP

Only the primary administrator can issue a high-entropy single-use code valid for 15 minutes by reauthenticating with the current password and session. The web API accepts only active ordinary human recipients, not bots, the administrator themselves, or privileged accounts. Issuing a code does not change the recipient's password or sessions until redemption. Redis stores only the SHA-256 digest, issuer ID, generation and fingerprints of current password hashes, not the raw secret or passwords. Binding the code to password state prevents replay of an already-used code if an older Redis AOF is replayed while the PostgreSQL password change survives. Cloning a stack does not restore old Redis session snapshots.

Issuance and redemption lock both user rows in ID order and recheck privileges and activation. Redis compare-and-set verifies the code and generation at redemption, then the password hash changes and all sessions are revoked while the lock is held. Redis failure does not report success; if the code was already consumed, a new one must be issued. Password, role and activity changes, and administrative revocation of all sessions, delete the recipient's temporary code and rotate the issuer generation. Limits on issuance, IP and IP/username pairs reduce abuse without globally locking recovery for a known username. Passwords, codes and raw validation inputs are not logged. Share recovery codes only through a verified private channel. Primary administrator access must be protected, because they can still recover ordinary accounts. Delegated admins cannot issue such codes.

The recipient receives a private notification, may cancel an active code, and after signing in can view the durable time of the last issuance and successful recovery. The notices are not shared with other users. This addresses hidden resets through the application, not an operator controlling the DB and server keys; there is no E2EE.

The primary administrator has an interactive local operator utility, unavailable over HTTP. It does not accept a password as a command-line argument.

#### Personal backup codes (0.9.48)

Active human users, including delegated administrators, may prepare five random personal recovery codes valid for one year by confirming the current password and a valid session. The primary administrator and bots are excluded from this web mechanism; the primary administrator can recover only via the interactive server-side tool. PostgreSQL stores SHA-256 digests and expiry, not raw codes. Raw values are returned only once and cannot be viewed by administrators through the API. Store them securely outside the messenger; each code is an independent recovery secret.

Regeneration replaces the previous batch. Users can revoke the batch by reauthenticating with the current password. Successfully redeeming one code changes the password, deletes the entire batch and revokes all sessions; the other codes then cease to work. A password, administrative role or account activation change also invalidates the batch. Generation, redemption and related changes are serialized by an exclusive user-row lock, with account state, expiry and digest rechecked. Management and redemption rate limits are shared across workers. The standard restore procedure removes personal recovery codes from the newly restored stack before starting the API; ordinary updates preserve them.

These codes provide an offline alternative to email recovery, **not a second authentication factor**. Optional TOTP is implemented separately; WebAuthn and email recovery are not implemented. An ordinary user who loses both password and codes may ask the primary administrator for recovery. A delegated administrator cannot receive an administrator-issued code; recovery without an available independent factor is not guaranteed. This policy does not protect against a server operator controlling the database and server secrets.

### JWT

- HS256 (PyJWT) with the environment `JWT_SECRET`. Required exp/sub/type/sid or jti claims are checked; existing token formats remain compatible.
- Access token: `sub`, `exp`, `type=access`, `sid` (refresh token jti). Lifetime: `JWT_EXPIRE_MINUTES`, 15 by default.
- Refresh token: `sub`, `exp`, `type=refresh`, `jti`. Lifetime: 30 days.
- Access validation requires the correct type, sub and sid, then `session_active` checks sid in Redis.
- Refresh tokens are not rotated; a token works until expiration or revocation.

### WebSocket

- Uses a single-use ticket, not JWT in a URL.
- `POST /auth/ws/ticket` stores `ws:ticket:{ticket} = user_id:sid` for 30 seconds.
- Atomic `GETDEL` consumes the ticket exactly once.
- Every heartbeat checks `session_active`; revocation closes the connection.

## 3. Sessions

| Mechanism | Implementation |
|---|---|
| Refresh cookie | HttpOnly, Secure=COOKIE_SECURE, SameSite=Strict, Path=/api/v1/auth (v1), Path=/auth (legacy), Max-Age=30d |
| Session marker | Redis `refresh:{user_id}:{jti}` → session generation |
| Session index and metadata | Redis `session:index:{uid}`, `session:meta:{uid}:{sid}`; approximate browser/OS, sign-in and update dates; no IP, raw User-Agent or tokens; TTL at most refresh lifetime |
| Revoke one session | `/auth/logout` deletes its marker and publishes revoke with sid |
| Revoke all sessions | `revoke_all` changes `session:version:{user_id}` and publishes revoke without sid |
| Password change/recovery | Calls `revoke_all` |
| Sign-out on another device | WS revoke closes connections with matching sid |

Only the session state is synchronized across browser tabs via storage events; the refresh token is not readable from JavaScript.

## 4. Authorization

- `get_current_user` validates JWT, active session and the active human account in PostgreSQL.
- `get_admin_user` permits the primary administrator identified by `ADMIN_USERNAME` and active delegated admins (`users.is_admin`); `get_primary_admin` permits only the primary. A server role does not grant reading other users' conversations via the standard API. Group/channel roles grant no server privileges.
- Each protected route checks the relevant membership, resource ownership, group/channel role or server role; bot tokens use separate dependencies.
- Ordinary direct messaging requires an accepted contact for the sender. The first send via `/chats/direct/messages` can establish the relation atomically. Both directions of blocking are enforced in either case.
- User search excludes blocked relations in both directions.
- Media access follows the table below.

### Media permissions

| Resource | Access |
|---|---|
| Attachment | Chat member; message not deleted |
| Unattached upload | Uploader only |
| Current user avatar | Any authenticated user (needed for search and chat list) |
| Previous user avatars | Owner only |
| Group avatar | Group member |
| Custom sticker | Public; authentication unnecessary |

## 5. Encryption

- Message text is encrypted with AES-256-GCM.
- Key: `CRYPTO_KEY`, 32 bytes encoded as 64 hex characters.
- Nonce: 12 random bytes from `os.urandom` per encryption.
- Legacy text/projection storage: `base64(nonce[12] + ciphertext + tag[16])`.
- Data is displayed to the client as plaintext over HTTPS.
- Encryption/decryption is performed in a thread pool rather than blocking the event loop.

Rich-v1 uses separate canonical AES-256-GCM envelope (HKDF domain `messenger/rich-content/v1` from existing key, fresh nonce, AAD message/chat/sender identity + digest of exact projection ciphertext). Both ciphertexts and format stored atomically; DB CHECK/trigger reject invalid pair, rich downgrade or partial ciphertext update. Server content CAS derives from identity/format/ciphertext, not plaintext digest; stale edit checked under chat lock. Full rich read verifies AAD, canonical doc and projection equality, on failure generic unavailable marker without doc/revision, no raw SQL/content in logs. Projection-only readers retain existing DB trust; not E2EE or protection against operator with key or control of database. [Data model](DATA_MODEL.md).

### Limitations

- This is **not E2EE**. The server holds the key; access to server or backup plus key allows reading history.
- Legacy text/projection uses no AAD; rich doc binds identity/ciphertext through AAD. Metadata (sender, time, chat) is not encrypted.
- Key rotation is not implemented. Losing `CRYPTO_KEY` makes history unreadable.
- On decrypt failure, the client receives an unavailable marker. The server logs error type, not message content.
- Media and Redis are not encrypted by the application.

## 6. Media

- MIME is checked using file signatures, not the client's Content-Type.
- Allowed images include JPEG, PNG, GIF, WebP, HEIC/HEIF. Other files use a restricted extension list and signature checks, and are served as attachments, not inline (see API).
- Ordinary images are decoded and re-encoded by Pillow; metadata is not copied (EXIF orientation is applied).
- GIF is limited to 500 frames and 50 megapixels.
- Avatars are resized to 512 px.
- Stickers have a 512 KiB limit, dimensions/frame restrictions and verified raster decoders; their extension comes from validated Content-Type rather than the filename. The public route accepts only raster files, sets nosniff, and overall/per-user sticker count limits apply.
- Ordinary attachments and avatars share the storage limit with per-user quotas and a minimum free disk reserve; stickers have separate count and size limits.
- Traversal is checked using `Path.resolve()` and `is_relative_to(MEDIA_DIR)`; deletion does not follow a final symlink.
- Protected files return `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`.
- Upload size is limited by `MEDIA_MAX_UPLOAD_MB`; supplied Nginx template uses `client_max_body_size 25M`.

### Limitations

- No antivirus scanning. The distributed Nginx templates include SPA CSP; external installations must configure it explicitly.
- Attachment deduplication stays within one account: server SHA-256, independent logical ACL, no direct physical blob routes, deletion after the last reference. Server hashes are not exposed by the API. SHA preflight accepts a client hint and returns the same miss for another account’s, inaccessible or nonexistent upload. A hit consumes the shared upload rate budget and per-user logical quota; ACL is rechecked under row locks.
- Media is not encrypted at rest by the application; protect it via filesystem permissions and disk encryption.
- Public `/media/emojis/*` is intentionally anonymous.
- Protected client images use Blob URLs, cached only in memory for the current session, not HTTP cache, Cache Storage or localStorage. Unused URLs are retained at most 60 seconds under count/size limits and revoked at logout. Files already viewed cannot be retroactively revoked.
- Unsent text drafts are saved unencrypted under the verified account ID, cleared on logout/account switch or loss of chat access. Old-account tabs cannot overwrite another account's draft store. Attachments, tokens and retry state are not stored as drafts. Sign out of shared devices.
- Stickers may be deleted by uploader or administrator. Legacy stickers with unknown owner are admin-only. Deletion of the configured primary administrator account is forbidden.

## 7. Input validation

- Pydantic schemas validate field length and format.
- `username`: 3–64 characters; password: at least 12 Unicode characters, up to 72 bytes.
- Message: up to 32,768 characters; emoji: up to 32.
- Group name: up to 128 characters.
- Entity IDs and cursors constrained to PostgreSQL INTEGER; delivery versions to BIGINT. New names are normalized and reject control/format characters. Neither v1 nor legacy validation errors return raw input.
- SQL uses SQLAlchemy parameters. Reactions are limited to 20 distinct reactions per user/message; repeated operations do not generate redundant events.
- WebSocket accepts only text heartbeat ping/ping:sync, up to eight per two seconds per socket; excess or other messages close it. The supplied Uvicorn configuration caps inbound WS messages at 1024 bytes.

Rich-v1 accepts only bounded strict JSON schema (raw HTTP ≤512 KiB before parse, canonical UTF-8 ≤192 KiB, plain ≤32,768 Unicode scalars, depth≤16, blocks/items≤256, runs≤1,024, mention occurrences≤256; full list in [API](API.md)). Duplicate keys, extra fields/HTML, NaN/Infinity and invalid Unicode rejected. Mark/URI allowlist server+client, absolute http/https/mailto without credentials/controls/unsafe schemes, fixed React elements/text only, links `noopener noreferrer`, no fetch/prefetch/preview or external image nodes. No client mention IDs: server resolves exact text tokens, code/link/URL/email excluded, existing ACL/blocked/active/group/admin/limits unchanged. Rich HTTP caps and WS bounded queue/replay in [architecture](ARCHITECTURE.md); rejection/overflow does not weaken ACL, durable sync on reconnect. Rich writes OFF does not hide history or allow bypass through old Markdown edit.

## 8. Transport and headers

- Production expects HTTPS behind Nginx; `COOKIE_SECURE=true` by default.
- Production WebSocket uses wss://.
- API sets X-Content-Type-Options: nosniff, X-Frame-Options: DENY and Referrer-Policy: no-referrer. Authenticated/auth responses use private, no-store. The supplied Nginx templates set SPA CSP (same-origin scripts, blob/data images, no objects or frames); TLS template sets HSTS without includeSubDomains. A live external VPS may have different settings: separately verify and apply these rules. Supplied logs exclude URL queries and referrer so one-time WS tickets are not logged.
- Interactive documentation (`/api/v1/docs`, legacy `/docs`) has no additional application authentication. Restrict its paths, schemas and assets in Nginx as needed on public installations.
- CORS is not configured; frontend and API require a common origin.

## 9. Rate limiting and resilience

- Sign-in: five attempts per 60 seconds per IP/username pair, 30 per username, 60 per IP. Successful and failed attempts count; Redis updates atomically. A team behind NAT is not globally locked after five attempts.
- History search: 40 requests/min per user, up to 250 decrypted candidates per page. Registration: 300/min per IP; WS tickets: 60/min per user; media and avatar uploads: 120/min per user; stickers: 20/min. Shared message write budget: 300/min per account by default, configurable via MESSAGE_WRITE_LIMIT_PER_MINUTE (30–5000). Counts send/edit/delete/reactions, first direct message, bot keys and incoming webhooks across devices/chats. Reading does not consume this budget; 429 with Retry-After, shared atomic Redis counters.
- WS send queues are limited to 100 messages per socket; slow clients disconnect.
- Image processing uses at most two threads per process.
- Media cleanup is serialized with an advisory lock. Read-only admin diagnostics have request, time and entry bounds, never follow symlinks or reveal filenames, and do not authorize deletion. Web quarantine/restore/purge in 0.9.55 is primary-admin-only with current password, bounded session-bound single-use ticket, atomic Redis generation verification and reference recheck under the shared lock. Descriptor-relative no-follow traversal; root/parent/inode/ctime/mtime/size checks; atomic no-overwrite renameat2 with no unsafe fallback. Purge only unreferenced files quarantined ≥7 days; no automatic retry of uncertain outcomes.
- Full disk rejects uploads; no automatic degradation.

### Trusted proxies

Rate limiting uses `request.client.host`. Without appropriate `FORWARDED_ALLOW_IPS` behind Nginx, all clients may appear under one Docker-bridge or loopback IP and share limits. Configure Uvicorn to trust only the actual proxy's forwarded headers.

## 10. Secrets and configuration

- Local secret-bearing `.env` and `.env.*` files must remain outside Git and images; placeholder templates and public frontend configuration can be tracked.
- Prepare secrets separately on the server. Restoration requires the original CRYPTO_KEY. External VPS scripts must not replace a server's env with the development one.
- `CRYPTO_KEY` must be 64 hex characters; bootstrap checks it.
- `JWT_SECRET` and `CRYPTO_KEY` have no defaults; startup fails without them.
- `COOKIE_SECURE` defaults to true; set false only for local HTTP.
- Production Compose passes database password to the container environment. Protect `.env` and the Docker host.

### Risks

- Python runtime packages are pinned in `requirements.lock`; hashes for every package are not independently validated. See the [initial audit](../AUDIT_0.9.md) for dependency checks dated 2026-12-25; this does not guarantee absence of vulnerabilities.
- `docker-compose.prod.yml` requires explicit `MEDIA_HOST_PATH` in the server's env.

## 11. Known limitations and recommendations

### Before public deployment

1. Verify the live external Nginx applies the recommended CSP, HSTS, X-Frame-Options and Referrer-Policy; templates provide them.
2. Restrict/disable interactive docs and API schemas if the deployment policy requires it.
3. Test common sticker deletion and administrator authorization after upgrading.
4. Configure trusted proxies for correct rate limiting.
5. Pin dependencies (lockfile and hashes) and update regularly.
6. Monitor /health/ready, disk, Redis and PostgreSQL.
7. Test backup recovery; history cannot be decrypted without CRYPTO_KEY.

### Medium priority

These are limitations or planned work, not implemented promises: refresh token rotation; media-at-rest encryption or encrypted volumes; upload antivirus scanning; WebAuthn and optional verified email recovery; tuning quotas/rate limits after real workloads (send/upload limits already exist); database message retention policy; S3-compatible media storage.

### If E2EE is required

The architecture uses server-side encryption, server-managed keys, search and media processing, so it is incompatible with E2EE. End-to-end encryption would require separate client-key management, changes to indexing and trust model, and a different architecture.

### Implemented TOTP and administrative audit

TOTP (RFC 6238) is available to human users, including the primary administrator, on an opt-in basis. Self-hosted templates set `TOTP_ENROLLMENT_ENABLED=false`: this gates **new enrollment**, not checking, recovering or managing an enrolled factor. No access/refresh/WS session is issued before the second step; replay protection is persisted in PostgreSQL, the seed is encrypted, and factor backup codes are separate from password-reset codes. The final backup code is recovery-only. TOTP is not phishing resistant. See the [TOTP backend contract](TOTP_BACKEND.md).

Administrative audit (migration 43) is implemented: typed append-only records, `GET /api/v1/admin/audit` restricted to the primary administrator, private no-store, bounded pagination and rate limiting. Records omit passwords, tokens and message text; this does not promise comprehensive operator auditing or protection against root. See [API](API.md) and the [data model](DATA_MODEL.md).

## 12. Responsible disclosure and privacy controls

The project does not yet have a public security disclosure process. Contact the repository owner privately rather than posting vulnerability details to a public issue.

User blocking is independent of contacts in `user_blocks`; legacy contacts.status=blocked is also checked during transition. Blocking applies both directions for new DMs, contact creation and directory visibility, not existing history/shared-channel membership. Only the initiator sees their block list. Blocking without a contact does not send the other user a private event.

Personal notification settings (`notification_level`, `notifications_muted`) are private to the profile/member owner. Conditional import does not overwrite existing preferences. WS events go only to the owner; settings are not ACLs or delivery/read controls.

New invite codes contain 16 cryptographically random alphanumeric characters, expire and can be revoked. Only active code values are revealed by the list to authorized administrators; registration and revocation share a lock.

Administrative deactivation prevents sign-in, refresh, HTTP and WebSocket (session generation is revoked, sockets closed). A server admin, channel owner or last active group admin cannot be deactivated. Chat/user locks serialize role and activation changes; reactivation requires a fresh session and preserves history/media.

Session list is owner-only. Individual revocation is restricted to that user's marker; revoking others changes generation atomically, preserves the current refresh TTL and closes remaining WebSockets. Legacy sessions are discovered with bounded SCAN; unknown dates are not fabricated, and new accounts need no scan.

Server roles since 0.9.34: `ADMIN_USERNAME` defines the protected primary; only they can manage delegation, which is checked in the current DB record per admin request. Delegated admins cannot manage roles, deactivate other admins or revoke another admin's sessions. Group/channel role confers no server privileges. Role change does not terminate an ordinary session, but administrative privileges cease immediately on revocation.

### Machine credentials

Bots do not accept passwords, JWT/refresh or WS tickets, and cannot be admins or channel owners. Dedicated API v1 routes require scoped Bearer tokens. The 256-bit secret is stored as SHA-256 and issued once; expiry, activation, revocation and membership are checked on each request, with IP/key limits. Deactivated/revoked keys are not restored upon activation. An already authorized concurrent request may complete; new ones fail. Do not grant read scope for send-only integrations.

### Incoming webhooks

A separately prefixed 256-bit secret is stored as SHA-256, accepted only in the Bearer header on its fixed route. It cannot change chat, read history, attach files or access normal routes. Creation requires existing bot membership in a group/channel; member deletion cascades to webhook deletion. Deactivation revokes keys atomically; expiry/revocation checked each request, IP/webhook limits. Messages have the bot badge. An accepted concurrent request may complete during revocation; new ones fail. Optional event_id enables idempotence; without it each successful POST creates a new message. Authentication/rate limiting remain unchanged.

### Outgoing webhooks

Worker and network disabled by default. Only exact allowlisted DNS names for public HTTPS recipients, port 443, no userinfo, query, fragment, redirects or proxies. All DNS answers must be public, transitional/local/reserved addresses rejected; TCP connects to the checked numeric IP, TLS SNI and certificate validate against original hostname, without re-resolving DNS. Timeout, body size, rate, active secrets and pending queue are bounded. Recipients must verify HMAC, timestamp and delivery_id. Signing key is encrypted with AES-GCM using CRYPTO_KEY, returned once, never allowed in URLs. A specific human command and fixed group/channel with bot membership are required; ACL is rechecked before delivery, and deletion/revocation stops future dispatch. Clear allowlist on an incident and additionally restrict API container egress. Never allow third-party domains you do not control.

### Backup restoration

A new restored stack does not accept old human sessions or machine credentials. Before API startup, bot_tokens, incoming_webhooks and outgoing_webhooks are revoked transactionally, pending/sending deliveries cancelled, and OUTGOING_WEBHOOK_ALLOWED_HOSTS set empty regardless of source env. Starting in 0.9.48, personal recovery codes in the new copy are also deleted. History/configuration survive; users sign in again, create new recovery codes and integration credentials as needed. The source and normal updates remain untouched. This prevents duplicating external events and accidental expansion of access when moving or cloning a stack.
