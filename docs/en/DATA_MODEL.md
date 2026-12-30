# Data model

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/DATA_MODEL.md) ([local](../DATA_MODEL.md))

Schema `48_rich_message_content` (rich-v1, writes disabled by default). PostgreSQL 19.0 is the source of truth. Redis stores temporary/auxiliary data: sessions, presence, Pub/Sub, offline inbox, media settings, group read positions, and profile status. Starting with 0.9.48, durable personal recovery codes are stored as digests in PostgreSQL.

## 1. ER diagram (main relationships)

```mermaid
erDiagram
    users ||--o{ recovery_codes : "user_id"
    users ||--o{ contacts : "user_id / contact_user_id"
    users ||--o{ chat_members : "user_id"
    chats ||--o{ chat_members : "chat_id"
    chats ||--o{ chat_messages : "chat_id"
    chats ||--o| channels : "chat_id"
    users ||--o{ channels : "owner_id"
    chats ||--o{ message_threads : "chat_id"
    message_threads ||--o{ chat_messages : "thread_root_id"
    chat_messages ||--o{ message_mentions : "message_id"
    users ||--o{ message_mentions : "user_id"
    users ||--o{ custom_emojis : "uploader_id"
    users ||--o{ chat_messages : "sender_id"
    chat_messages ||--o{ chat_message_reactions : "message_id"
    chat_messages ||--o{ chat_messages : "reply_to_id"
    media_files ||--o{ chat_messages : "media_id"
    media_blobs o|--o{ media_files : "blob_id"
    users ||--o{ media_files : "uploader_id"
    users ||--o{ user_avatars : "user_id"
    chats ||--o{ chat_avatars : "chat_id"
    users ||--o{ invite_codes : "created_by / used_by"
    chats ||--o{ message_delivery : "chat_id"
    custom_emojis ||--o{ chat_message_reactions : "custom_emoji_id"
```

## 2. Tables

### users

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | Identifier |
| username | varchar(64) | UNIQUE, INDEX | Login |
| password_hash_mfa | varchar(256) | NOT NULL | bcrypt, ORM password_hash |
| auth_epoch | bigint | NOT NULL, >=0 | credential change generation |
| factor_session_epoch | bigint | NOT NULL, >=0 | durable account-wide session revision (historical name; JWT factor_epoch) |
| last_seen | timestamptz | NOT NULL, default now(), on update | Legacy profile update timestamp |
| last_activity_at | timestamptz | nullable | Actual last presence, no fabricated history |
| show_last_seen | boolean | NOT NULL, default true | Privacy preference |
| notification_level | varchar(8) | nullable, CHECK all/mentions/off | Personal notification preference; null until selected/imported |
| dnd_until | timestamptz | nullable | Private UTC expiry of temporary DND, delivery unchanged |
| dnd_schedule_start, dnd_schedule_end | smallint | nullable | Local wall-clock minutes, 0–1439, distinct |
| dnd_schedule_timezone | varchar(64) | nullable | Validated IANA zone; all three fields set or all NULL |
| is_active | boolean | NOT NULL, default true | Account can use API and sign in |
| deactivated_at | timestamptz | nullable, CHECK state | Current deactivation time |
| is_admin | boolean | NOT NULL, default false, CHECK active account | Delegated admin; primary determined by ADMIN_USERNAME |
| is_bot_mfa (ORM is_bot) | boolean | NOT NULL, default false, CHECK not also admin | Machine account |
| recovery_requested_at | timestamptz | nullable | Last temporary-code issuance; private |
| recovery_used_at | timestamptz | nullable | Last successful password recovery; private |

User deletion cascades to messages, reactions, contacts, membership and invites. Messages are physically deleted, not anonymized. Administrative deactivation (0.9.32) is a distinct operation preserving rows, messages, files and membership.

### recovery_codes (0.9.48)

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| user_id | integer | FK users.id CASCADE, part of PK | Personal code owner |
| digest | varchar(64) | part of composite PK | SHA-256 digest of random code, never raw secret |
| expires_at | timestamptz | NOT NULL | Expiry |

Composite primary key (user_id, digest). A batch of five codes valid one year is generated after reauthentication of an active human (primary admin excluded). Issuance, revocation and redemption serialized with user-row lock; regeneration replaces batch. Successfully redeeming one code deletes entire batch and revokes sessions. Password, role and activity changes invalidate batch. Raw secrets are never persisted and are returned once. Restore to a **new copy** deletes all personal codes before API startup; source and normal updates preserve them. See [Security](SECURITY.md).

### contacts

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| user_id | integer | FK users.id CASCADE, INDEX | Record owner |
| contact_user_id | integer | FK users.id CASCADE, INDEX | Contact |
| has_unread | boolean | NOT NULL, default false | Direct chat unread flag |
| status | enum contact_status | NOT NULL, default pending | pending/accepted/blocked |

UNIQUE(user_id,contact_user_id) prevents race duplicates. Relations stored in two rows, mutations serialized by advisory lock.

### invite_codes

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| code | varchar(16) | UNIQUE, INDEX, NOT NULL | Single-use invitation |
| created_by | integer | FK users.id CASCADE | Admin |
| used_by | integer | FK users.id CASCADE, nullable | Who redeemed |
| used_at | timestamptz | nullable | Redemption time |
| created_at | timestamptz | nullable, default now | Creation (legacy unknown) |
| expires_at | timestamptz | nullable | Expiry (legacy may be absent) |
| revoked_at | timestamptz | nullable | Unused-code revocation |

New invites last seven days by default; admin sets 1–720 hours. Registration/revocation lock same row with SELECT ... FOR UPDATE, recheck expiry after locking and before creating user. Legacy no-expiry invites unchanged automatically.

### chats

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| type | enum chat_type | NOT NULL, default direct | direct/group |
| name | varchar(128) | nullable | Group name |
| created_at | timestamptz | NOT NULL, default now() | |
| created_by_id | integer | FK users.id SET NULL, nullable | Group creator |
| archived | boolean | NOT NULL, default false, CHECK group-only | Archive group/channel |

SELECT ... FOR UPDATE on chats row serializes chat writes.

### channels

| Column | Type | Constraints |
|---|---|---|
| chat_id | integer | PK, FK chats.id CASCADE |
| owner_id | integer | FK users.id RESTRICT, NOT NULL, INDEX |
| slug | varchar(64) | 3–64 ASCII characters, partial UNIQUE for public |
| visibility | varchar(7) | public/private, NOT NULL |
| description | varchar(512) | NOT NULL |

Extends group without replacing shared ACL. An ordinary group lacks a channels row and stays closed.

### user_blocks

Composite PK (blocker_id, blocked_id), both FK users CASCADE, created_at, no self-block, blocked_id index. Independent of contacts/chats. Migration 21 copies contacts.status=blocked; legacy markers also checked to avoid reopening access. Downgrade below 21 blocked if independent blocks would be lost; use compatible backup.

### chat_members

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| chat_id | integer | FK chats.id CASCADE, NOT NULL | |
| user_id | integer | FK users.id CASCADE, NOT NULL | |
| role | enum chat_role | NOT NULL, default member | admin/member |
| last_read_message_id | integer | nullable | Read position (migration 14) |
| hidden | boolean | NOT NULL, default false | Personal direct-chat visibility, not ACL or history (migration 20) |
| favorite | boolean | NOT NULL, default false | Personal favorite |
| manual_unread_token | uuid | nullable | Personal unread marker, independent of read position |
| notifications_muted | boolean | nullable | Personal mute; null until selected/imported |

UNIQUE(chat_id,user_id), ix_chat_members_user_id. Read position is numeric not FK; removing message must not rewind reads.

### chat_messages

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| chat_id | integer | FK chats.id CASCADE, NOT NULL, INDEX | |
| sender_id | integer | FK users.id CASCADE, NOT NULL | |
| content_encrypted | text | NOT NULL | Encrypted original Markdown or server plain projection |
| content_format | varchar(16) | NOT NULL, default markdown-v1 | markdown-v1 or rich-v1 |
| rich_content_encrypted | text | nullable, CHECK pair/envelope | Separate encrypted canonical rich-v1 doc |
| media_id | integer | FK media_files.id SET NULL, nullable | Attachment |
| reply_to_id | integer | FK chat_messages.id SET NULL, nullable | Reply |
| thread_root_id | integer | nullable, composite FK with chat_id | Stable thread anchor |
| created_at | timestamptz | NOT NULL | clock_timestamp() on send insertion |
| updated_at | timestamptz | nullable, on update | |
| is_deleted | boolean | NOT NULL, default false | Soft deletion |

Index ix_chat_messages_chat_id. Reply may point to a deleted message; rendering hides quote but retains reply_to_id.

Schema48 adds separate canonical rich-v1 storage without rewriting old text. `content_encrypted` for `markdown-v1` remains original encrypted Markdown; for `rich-v1` it is encrypted **server-generated** plain projection used by scalar preview/search. `rich_content_encrypted` is separate canonical UTF-8 doc in AES-256-GCM envelope with version prefix, fresh nonce, HKDF domain `messenger/rich-content/v1` from existing `CRYPTO_KEY`, AAD binds message/chat/sender IDs and digest of exact projection ciphertext. Rich full read checks canonical doc and projection equality; projection-only readers defer rich ciphertext and retain former DB-row trust model.

`ck_chat_message_rich_pair` admits only `markdown-v1`/NULL or `rich-v1`/bounded non-NULL `rv1:` envelope (44–262,188 chars); partial `ix_chat_messages_rich_id` supports rich integrity/scans. `guard_rich_message_write` BEFORE UPDATE rejects rich downgrade, related ID change and updating only one ciphertext; other fields/soft delete/reactions unaffected. New send/edit commits both fields in existing chat-locked transaction before publish; style-only edit also rotates both ciphertexts and delivery version. CAS content revision derived server-side from identity/format/exact ciphertexts, independent of reactions; no separate plaintext digest or stored client token. `rich_mentions` are derived render-only offsets, not client attributes/new ACL source. Plaintext doc/HTML not stored in PostgreSQL. Downgrade 48 intentionally refused even for empty DB; rollback only by separate restore of matching pre-migration backup with key, never fake stamp.

### chat_message_reactions

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| message_id | integer | FK chat_messages.id CASCADE, NOT NULL, INDEX | |
| user_id | integer | FK users.id CASCADE, NOT NULL | |
| emoji | varchar(32) | NOT NULL | Unicode or :shortcode: |
| custom_emoji_id | integer | FK custom_emojis.id SET NULL, nullable | Custom sticker |
| created_at | timestamptz | NOT NULL, default now() | |

UNIQUE(message_id,user_id,emoji) makes repeated reactions idempotent.

### media_files

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| id | integer | PK | |
| uploader_id | integer | FK users.id CASCADE, NOT NULL | Uploader |
| blob_id | integer | FK media_blobs.id RESTRICT, nullable, INDEX | Physical blob; NULL for legacy files |
| message_id | integer | FK chat_messages.id SET NULL, nullable | Legacy binding |
| path | varchar(512) | NOT NULL, INDEX | Protected API path /media/YYYY/MM/DD/... |
| original_name | varchar(256) | NOT NULL | Filename |
| size | integer | NOT NULL | Processed-image or original-file size |
| created_at | timestamptz | NOT NULL, default now() | |

message_id is not used for access decisions: ACL checks membership and ChatMessage.media_id. Legacy column retained for compatibility.

### media_blobs (0.9.51)

| Field | Type and constraints | Purpose |
|---|---|---|
| id | integer PK | Identifier |
| owner_id | FK users.id SET NULL, nullable | Deduplication scope, not ACL |
| raw_sha256, profile | varchar(64) | Server SHA-256 of original bytes and transform-profile hash |
| raw_size, size | integer, >= 0 | Original and physical sizes |
| output_sha256 | varchar(64) | SHA-256 of stored bytes |
| path | varchar(512), UNIQUE | Private physical path /media/blobs/YYYY/MM/DD/... |
| created_at | timestamptz | Creation time |

UNIQUE(owner_id, raw_sha256, profile) prevents duplicate storage. Logical records have independent ACL and user quota. Physical paths are not API URLs. The blob is removed only without remaining references; row locks and FK RESTRICT protect races. Legacy records retain NULL blob_id and their original path.

### user_avatars

| Column | Type | Constraints |
|---|---|---|
| id | integer | PK |
| user_id | integer | FK users.id CASCADE, INDEX |
| path | varchar(512) | NOT NULL |
| original_name | varchar(256) | NOT NULL |
| size | integer | NOT NULL |
| created_at | timestamptz | NOT NULL, default now() |

### chat_avatars

Analogous to user_avatars with chat_id FK chats.id CASCADE.

### custom_emojis

| Column | Type | Constraints |
|---|---|---|
| id | integer | PK |
| shortcode | varchar(64) | UNIQUE, NOT NULL |
| file_location | varchar(256) | NOT NULL |
| uploader_id | integer | FK users.id SET NULL, nullable, INDEX |
| created_at | timestamptz | NOT NULL, default now() |

### message_delivery

| Column | Type | Constraints | Purpose |
|---|---|---|---|
| version | bigserial | PK | Global change position |
| chat_id | integer | FK chats.id CASCADE, NOT NULL | |
| message_id | integer | UNIQUE, NOT NULL | No FK: survives physical message deletion |
| sender_id | integer | nullable | Idempotent request actor |
| client_id | uuid | nullable | Idempotence key |

UNIQUE(chat_id,sender_id,client_id) protects repeat send; (chat_id,version) index supports /changes. Version is a global sequence, not a local chat counter: monotonic but gaps allowed within a conversation.

## 3. Redis keys

| Key | Type | TTL | Purpose |
|---|---|---|---|
| refresh:{user_id}:{jti} | string | 30 days | Refresh marker with session generation |
| session:version:{user_id} | string | none | Session generation changed by revoke_all |
| session:index:{uid}, session:meta:{uid}:{sid}, session:scan:{uid} | auxiliary | refresh lifetime or separate scan TTL | Bounded session index/metadata and legacy scan mark |
| password-reset:target:{uid} | string (JSON) | 900 seconds | Temporary-code SHA-256 digest, issuer ID/epoch and password fingerprints, not raw code |
| password-reset:issuer-epoch:{uid} | string | 1800 seconds | Temporary-code issuance generation |
| ws:ticket:{ticket} | string | 30 seconds | Single-use WS ticket, user_id:sid |
| ws:online:{user_id} | ZSET | 45 seconds | Device leases socket_id→expiry |
| ws:pending:{user_id} | LIST | 300 seconds | Missed message IDs, up to 50 |
| chat:reads:{chat_id} | HASH | none | Group start and user_id→message_id |
| profile:status:{user_id} | string | none | Profile text status |
| admin:media:quality | string | none | JPEG quality override |
| admin:media:max_size | string | none | Max dimension override |
| admin:media:colors | string | none | Legacy compatibility setting |
| admin:media:max_upload_mb | string | none | Active upload limit, no higher than installation ceiling; backed up |
| admin:storage:overview:v2 | JSON | 30 s | Aggregate DB/attachment/avatar/filesystem sample; excluded from backup |
| login:attempts:ip:{ip}, login:attempts:account:{digest}, login:attempts:pair:{ip}:{digest} | string | 60 seconds | Atomic login counters and username digest |
| register:attempts:{ip}, ws:ticket-requests:{user_id} | string | 60 seconds | Registration/WS ticket limits |
| media:upload-attempts:{user_id}, emoji:upload-attempts:{user_id}, search:attempts:{user_id} | string | 60 seconds | Per-account resource limits |

Redis is not authoritative for history or personal recovery codes. Normal restarts with retained volume may preserve keys. If data is cleared: users reauthenticate, presence and offline inbox reset, group read positions fall back to start, media config returns to config.py defaults, profile statuses and temporary reset codes disappear. Personal PostgreSQL backup codes survive, but redemption requires working Redis for rate limiting and session revocation.

## 4. Migrations

Linear Alembic chain, current head 48_rich_message_content.

| Revision | Change | Note |
|---|---|---|
| 01_media_files | Create media_files | Historical starting point |
| 02_reactions_and_replies | Reactions/replies in legacy schema | |
| 03_group_media_reactions | Group media/reactions | |
| 04_message_read_at | Message reads | |
| 05_unique_constraints | Unique contacts/members | |
| 06_indexes | Message indexes | |
| 07_add_chat_models | custom_emojis, chats, chat_members, chat_messages | |
| 08_drop_old_tables | Remove messages, groups, group_* | Empty downgrade(), cannot reverse |
| 09_fix_media_files_fk | Point media_files FK to chat_messages | |
| 10_increase_emoji_column | Widen emoji column | |
| 11_drop_nonce_tag | Remove nonce/tag from chat_messages | Old pre-GCM data, irreversible drop |
| 12_add_avatars | user_avatars, chat_avatars | |
| 13_delivery | message_delivery | |
| 14_read_positions | chat_members.last_read_message_id | |
| 15_media_access_indexes | Media/avatar path and chat_messages.media_id indexes | Content unchanged |
| 16_channels | Channel directory and owner | Existing groups unchanged |
| 17_message_threads | Stable anchors and thread_root_id | History preserved |
| 18_message_mentions | Participant mentions | No plaintext index |
| 19_emoji_ownership | Nullable sticker uploader_id | Old ownerless stickers admin-delete-only |
| 20_direct_visibility | chat_members.hidden | Existing dialogues visible, history/membership unchanged |
| 21_user_blocks | Private block table | Backfill legacy block, no new contacts |
| 22_chat_archive | Group/channel archive | Active by default; downgrade protected |
| 23_chat_favorites | Favorite per membership | Off by default; downgrade protected |
| 24_manual_unread | Private unread token | UUID generation separate from read position; downgrade protected |
| 25_thread_follows | Personal thread follow | Anchor/membership FK, privacy/history preserved |
| 26_thread_reads | Independent thread read position | Follows survive, old replies read |
| 27_last_seen | Actual presence and visibility | No fabricated previous presence, visible by default |
| 28_saved_messages | Personal bookmarks | user/message unique, membership/message FK cascade |
| 29_pinned_messages | Shared pins | Chat/message cascade, nullable actor, max 50 per chat |
| 30_notification_preferences | Personal notification sync | Nullable until imported; downgrade protected |
| 31_invite_management | Invite management | Nullable legacy times, finite new code and revoke; downgrade protected |
| 32_account_activation | Reversible deactivation | NOT NULL is_active, timestamp, downgrade blocked for inactive accounts |
| 33_server_roles | Delegated server admins | is_admin default false NOT NULL, active only, downgrade protected |
| 34_bot_tokens | Machine accounts/keys | is_bot default false NOT NULL, not admin; bot_tokens digests, scopes, expiry/revocation; downgrade protected |
| 35_incoming_webhooks | Fixed-chat incoming webhooks | Membership FK CASCADE, hash, expiry/revocation |
| 36_outgoing_webhooks | Signed outgoing events | Membership config, encrypted signing key, ID-only outbox and bounded attempts |
| 37_recovery_notices | Private recovery notices | Last issuance/success time; downgrade protected when notices exist |
| 38_personal_recovery | Personal backup codes | SHA-256 digests, user FK CASCADE, composite PK, expiry; downgrade protected when codes exist |
| 39_media_blobs | Physical deduplication | Nullable blob_id, legacy paths unchanged; downgrade refused when blobs exist |
| 40_temporary_dnd | Temporary Do Not Disturb | Nullable UTC expiry, downgrade blocks loss of active periods |
| 41_scheduled_dnd | Daily quiet hours | Three nullable fields, all-or-none CHECK, downgrade blocks loss of configured schedules |
| 42_group_mentions | Group mention snapshots | Nullable kind, private membership-bound recipients, downgrade protects recorded broadcasts |
| 43_admin_audit | Append-only administrative audit | Typed events; downgrade refuses loss of existing audit |
| 44_video_posters | Video posters | One bounded JPEG per blob, refuses destructive downgrade |
| 45_totp_login_core | TOTP core | private user_totp, backup digests, login tickets; auth_epoch; two physical auth columns renamed, downgrade guard |
| 46_totp_management | TOTP management | pending proof and private audit, downgrade guard |
| 47_factor_session_epoch | Durable factor epoch | signed session epoch and exact recovery parent association |
| 48_rich_message_content | Additive rich-v1 | format/projection + canonical encrypted doc, CHECK/trigger/partial index; legacy bytes untouched, downgrade refused |

### Clean installation

python -m app.scripts.bootstrap_db checks CRYPTO_KEY format (64 hex). On empty DB creates models and stamps 48_rich_message_content within one transaction. Existing previous revision requires proper alembic upgrade head, not bootstrap; unknown revision or missing tables stops script. Creates ADMIN_USERNAME if no users; password from ADMIN_PASSWORD or interactive prompt.

### Existing database

Upgrade through chain with python -m alembic upgrade head, without skipping migrations or manually stamping. Production: consistent backup and migrations from verified new image with older API stopped; see [Deployment](DEPLOYMENT.md). alembic/env.py loads .env using python-dotenv and DATABASE_URL environment.

### Schema change rules

Only new migrations, never edit applied files. Review autogeneration manually (alembic revision --autogenerate -m "..."). Test migration/rollback on isolated production copy; never rewrite history to bypass guards.

## 5. Data lifecycle

| Action | Consequences |
|---|---|
| Registration | users and invite mark |
| Add contact | Two accepted contact rows |
| Block | Add/remove owner's user_blocks entry, check legacy markers |
| Send message | chat_messages, message_delivery, unread update |
| Edit | New content_encrypted (rich: also rich_content_encrypted), new delivery version |
| Delete message | is_deleted=true, new delivery version; file without live references removed after commit |
| Reaction | Insert/delete chat_message_reactions, new delivery version |
| Read | chat_members.last_read_message_id |
| Delete chat | Cascade messages/members, file cleanup after commit |
| Delete account | Cascade messages, reactions, contacts, membership, invites, recovery codes; file cleanup after commit |
| Media cleanup | General TTL (including older live attachments) and stale unattached uploads |
| Personal recovery (0.9.48) | One code changes password, deletes batch and revokes sessions |
| Password, role, activity change | Invalidates temporary codes and deletes personal codes from 0.9.48 |
| Restore new copy | No old Redis sessions; revoke machine keys, cancel outgoing queue; remove personal codes from 0.9.48 |

No general DB message retention policy; quota checked at upload.

### Threads (migration 17)

message_threads(root_id PK, chat_id FK CASCADE) stable root and chat; unique(chat_id,root_id). chat_messages.thread_root_id nullable; composite FK(chat_id,thread_root_id) restricts to same chat. Index(chat_id,thread_root_id,id) supports timeline/replies. Deleting the root message/author account preserves anchor and other replies. Chat deletion cascades threads; legacy messages retain NULL without rewriting.

### Follows and collections

- thread_follows: composite PK(user_id,root_id), chat_id, following, last_read_reply_id (position, not FK); CASCADE FK anchor and membership pair.
- saved_messages: id PK, user_id, chat_id, message_id FK CASCADE, saved_at; UNIQUE(user_id,message_id), FK(chat_id,user_id) membership CASCADE. Private bookmarks recheck source message ACL before disclosure.
- pinned_messages: id PK, chat_id/message_id FK CASCADE, pinned_by_id FK SET NULL, pinned_at; UNIQUE(message_id). Max 50 pins/chat enforced by service.

### Mentions (migration 18)

message_mentions(message_id,user_id,username): composite PK and message/user CASCADE FKs, (user_id,message_id) index. ID survives rename; text remains encrypted, no plaintext index. Directory checks current chat membership.

### Bots and API tokens

users.is_bot separates machine accounts; no human sessions or admin roles. bot_tokens: bot_id FK CASCADE, name, unique SHA-256 token_hash (not raw), short prefix, scope mask 1–7, created_at, expires_at, revoked_at. Issue/revoke serialized with bot-row lock; deactivation atomically revokes.

### Incoming webhooks

incoming_webhooks fixes (chat_id,bot_id) with FK on unique membership. Removing membership/group cascades, account deactivation atomically revokes. Unique SHA-256 token_hash, partial prefix, creation/expiry/revocation dates. With event_id, deterministic UUID derived from webhook ID and event_id uses existing delivery ledger. Since 0.9.47 event_id is optional; without it client_id is absent and every successful request creates a new message.

### Outgoing webhooks

outgoing_webhooks: fixed membership FK CASCADE, URL, trigger, AES-GCM encrypted signing key, expiry/revocation, diagnostics and dropped_count. outgoing_deliveries: webhook/message FKs CASCADE, unique pair, created_at/next_attempt_at, attempts 0–3, state pending/sending/delivered/failed/cancelled. No copies of message text or recipient responses. Matching events created in same message transaction; worker claims FOR UPDATE SKIP LOCKED with lease, rechecks ACL and state. Terminal records retained seven days.

Group mentions store the kind (channel/here) in chat_messages and a private snapshot in group_mention_recipients (message_id, member_id). Cascading membership deletion removes the group entry; clients never receive the audience list.

### Video posters

`video_posters` (migration 44) is one JPEG BYTEA of 1..65536 bytes per `media_blobs.id`, FK ON DELETE CASCADE. Included in global physical and owner quota; restores through PostgreSQL backup. Access through the original video's logical ACL, never by blob ID. Downgrade with nonempty table is refused.
