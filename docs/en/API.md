# HTTP API and WebSocket

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/API.md) ([local](../API.md))

Public API v1 is mounted at /api/v1. Swagger UI: /api/v1/docs; OpenAPI: /api/v1/openapi.json. Older /docs and /openapi.json are retained for compatibility. Swagger UI and ReDoc load locally bundled JS/CSS from /docs/assets/ with the appropriate v1 prefix; no CDN or Google Fonts.

OpenAPI and the separate WS JSON Schema are machine-readable sources for exact fields, types and required/optional status. Examples below are illustrative and may omit additive fields; sample message values are preserved across languages. API contract v1 is independent of product version 0.9.x.

## 1. Conventions

- Standalone (including offline) default origin http://127.0.0.1:8080, base URL http://127.0.0.1:8080/api/v1. Configure HTTPS for remote access. Docs assets are bundled and require no CDN; see [Deployment](DEPLOYMENT.md).
- Base URL for new clients: https://messenger.example.com/api/v1. Paths here are relative to it, e.g. POST /auth/login means POST /api/v1/auth/login. Legacy root paths remain compatible.
- Returned media paths are stable (e.g. /media/...). For private files, prepend API base URL, then use Bearer: /api/v1/media/... and display Blob. Public /media/emojis/... may be used origin-relative without token.
- WebSocket v1: /api/v1/ws, ticket /api/v1/auth/ws/ticket. Health remains /health/live and /health/ready.
- JSON except file uploads (multipart/form-data) and binary media. OpenAPI describes typed success responses for chats, history, sync deltas, sends/retries, reactions and members. Distinguish missing fields from explicit null.
- Human protected routes use Authorization: Bearer <access_token>. Refresh is in HttpOnly refresh_token cookie, Path=/api/v1/auth (legacy /auth). Use one base URL for login, refresh and logout; migration to v1 requires fresh sign-in.
- API v1 HTTP errors contain stable error.code, human-readable error.message and compatible detail. Legacy retains {"detail":"..."}.
- Dates ISO 8601; IDs integers.
- Chat operations require current membership and relevant privileges. Profile, server administration, bots and integrations have separate ACLs; machine tokens do not substitute for user access tokens.

### Compatibility and pagination

Within v1, fields/types/semantics are not removed or changed, optional parameters not made mandatory. Additive fields, endpoints and event types allowed; ignore unknown fields/events. Breaking change needs a separate API version and compatibility period; legacy not removed without migration.

History and gallery use cursor (exclusive ID bound, newest first). Pass next_cursor until null. limit 1–100, default 50 history, 100 gallery. /changes uses delivery version rather than message ID: after exclusive, through inclusive, limit 1–100, default 50. When has_more=true, use returned sync_cursor as after and the same through. limit includes deletion entries.

### v1 error handling

Application-generated HTTP 4xx/5xx in API v1, for example:

```json
{
  "error": {"code": "not_found", "message": "Message not found"},
  "detail": "Message not found"
}
```

Stable identifier is error.code; human message can change/localize. HTTP status and standard headers (WWW-Authenticate, Allow, Retry-After) preserved. Never branch on translated error text. Compatibility detail is string or field-error list.

| HTTP | error.code |
|---|---|
| 400 | bad_request |
| 401 | unauthenticated |
| 403 | forbidden |
| 404 | not_found |
| 405 | method_not_allowed |
| 409 | conflict |
| 410 | gone |
| 413 | payload_too_large |
| 415 | unsupported_media_type |
| 422 | validation_error |
| 429 | rate_limited |
| 500 | internal_error |
| 503 | service_unavailable |
| 507 | insufficient_storage |
| Other HTTP status | http_error |

Validation error (422):

```json
{
  "error": {"code": "validation_error", "message": "Request validation failed"},
  "detail": [{"loc": ["body", "username"], "msg": "Field required", "type": "missing"}]
}
```

Raw field input, validator ctx and tracebacks are not returned. Nginx (request size/upstream failure) errors and WebSocket closures need not have JSON form. Handle HTTP status/network failures. v1 compatibility permits additive fields and responses; examples are not exhaustive.

## 2. Authentication

### POST /auth/register

Register with a single-use invitation.

```json
{
  "username": "alice",
  "password": "secret123",
  "invite_code": "Ab12Cd34Ef56Gh78"
}
```

Response 200:

```json
{
  "access_token": "<jwt>",
  "token_type": "bearer"
}
```

Refresh cookie set. Errors: 400 invalid/used invite, 409 username unavailable, 422 validation.

### POST /auth/login

```json
{
  "username": "alice",
  "password": "secret123"
}
```

200, same response for accounts without MFA. Optional TOTP: enrolled account returns a 202 challenge; see [TOTP_BACKEND](TOTP_BACKEND.md) for contract and gates. 401 invalid credentials; 429 five attempts/60 seconds per IP/username pair, 30 per username or 60 per IP.

### POST /auth/refresh

Empty body; uses refresh_token cookie. 200 new access_token with same sid; 401 missing/invalid/revoked cookie.

### POST /auth/logout

Empty body. Revokes refresh session, publishes internal revoke for WS, clears cookie. 204.

### POST /auth/change-password

```json
{
  "old_password": "secret123",
  "new_password": "newsecret123"
}
```

204; revokes all user sessions; 400 wrong current password, 422 length/encoding, 429 with Retry-After for temporary rate limiting. Password changes share limits across workers: five requests per 15 minutes per account and 30 requests per minute per IP, including successful requests. An invalid new password is rejected before consuming the budget.

### Account recovery without SMTP (0.9.46–0.9.48)

- POST /admin/users/{user_id}/password-reset: primary-admin-only Bearer, JSON {"admin_password":"<administrator password>"}. Active ordinary human target only (not bot, self, primary or delegated admin). 201 {"code":"<single-use code>","expires_in":900}, no-store. Full code only shown once; deliver through a verified private channel, not URL or shared chat.
- POST /auth/reset-password: no Bearer; JSON {"username":"<login>","code":"<code>","new_password":"<new password>"}. 204; no new session, sign in separately. Revokes all previous access/refresh/WS sessions. Invalid, stale, used or expired code gives uniform 400; 422 validation, 503 temporary Redis unavailability, 429 rate limit. New password 12 Unicode characters minimum, 72 bytes maximum.
- DELETE /auth/password-reset: authenticated user cancels their own active administrator-issued code (204 idempotent). GET /users/me private-only fields recovery_requested_at, recovery_used_at, recovery_pending; issuance/use/cancel events delivered only to their devices.
- Personal backup codes (0.9.48): all three endpoints require current-account Bearer. GET /auth/recovery-codes returns 200 {"count":5,"expires_at":"2027-12-26T09:00:00+00:00"} (valid codes only, otherwise {"count":0,"expires_at":null}). POST /auth/recovery-codes with current password {"password":"..."} replaces batch and returns 201 with count, expires_at, codes (five raw msng_saved_… secrets, returned once). DELETE /auth/recovery-codes with the same JSON revokes batch, returns 200 {"count":0,"expires_at":null}. Active own human account including delegated admin, except primary; private,no-store responses. Valid 365 days. Any valid code can be redeemed via existing POST /auth/reset-password; successful recovery or ordinary password change invalidates all codes and all sessions. Role/activity changes also invalidate batch. Safely store raw codes outside app/Git. Management errors: 400 wrong password, 401 invalid session, 403 disallowed account, 422 validation, 429 (five manage attempts per account/15 min), 503 Redis. Digests in PostgreSQL, not Redis; restore to new copy removes them before API start, ordinary update preserves. Not a second factor.
- Administrator-issued codes have 256 random bits, stored as Redis SHA-256 digest with 15-min TTL, reissue replaces old. Atomic redemption and binding to password/auth state; password, administrative role, activation and forced session revocation invalidate affected temporary codes. Only temporary administrator-issued codes do not appear in PostgreSQL backup; personal SHA-256 digests are removed from new restore. Primary admin recovery local interactive operator only; see [Operations](OPERATIONS.md#primary-administrator-password-recovery).

### POST /auth/invite

Admin only. 200:

```json
{ "code": "Ab12Cd34Ef56Gh78" }
```

New 16-random-character invitations expire in seven days. Legacy response unchanged. Expired/revoked/used codes rejected uniformly.

### Invite management (admin only)

- GET /admin/invites?status=active&cursor=&limit=30: {invites,next_cursor}, ID order, active/used/expired/revoked/all. Code disclosed only for active invite. Legacy creation dates may be null; expiry may be missing.
- POST /admin/invites body {ttl_hours:168} (integer 1–720): creates finite single-use code, 201 record.
- PATCH /admin/invites/{invite_id}/revoke: atomic active-invite revocation without deletion, {id,status,revoked_at}. Repeat idempotent; used/expired unchanged.
- Completed invite cleanup (0.9.45, primary only): DELETE /admin/invites/{invite_id} deletes one completed record, 204, 409 active, 404 missing. POST /admin/invites/cleanup {"status":"used"} (or expired/revoked/inactive) returns {"deleted":N}; inactive combines three completed states, active/all invalid. Only invite rows deleted; accounts, sessions, messages, membership untouched; removed codes no longer accepted. Single delete locks same row as registration. Explicit owner action only. INFO logging records actor and ID/count, not code.

### Account management (admin only)

- GET /admin/users?q=&status=all&cursor=&limit=30: {users,next_cursor} with ID, username, is_admin/is_primary_admin, is_active/deactivated_at. all/active/inactive. No passwords/private data.
- PATCH /admin/users/{user_id}/active {active:false} disables; {active:true} reactivates. Preserves history and membership; previous sessions revoked. 401 for disabled token, 403 non-admin or administrator target, 409 channel ownership or last active group admin.
- Disabled accounts hidden in directory/member invitations but retained in history. Direct profile peer_active:false; contacts/members is_active:false; new DMs rejected until reactivated.

### Active sessions (0.9.33)

- GET /auth/sessions?offset=0&limit=30: {current_session,sessions,next_offset,legacy_scan_pending}; session ID, approximate browser/platform, sign-in/update/expiry dates (unknown legacy dates null), no IP or token.
- DELETE /auth/sessions/{session_id}: revoke own session only (204 idempotent), clear refresh cookie if current.
- POST /auth/sessions/revoke-others: atomic generation revocation of other sessions; current access/refresh remain valid without TTL extension.
- POST /admin/users/{user_id}/revoke-sessions: admin ends other-account sessions without disabling account.

### Server roles (0.9.34)

- PATCH /admin/users/{user_id}/role {role:"admin"} or {role:"member"} primary-only (ADMIN_USERNAME). Primary cannot be demoted/deactivated; inactive users cannot be promoted.
- is_admin profile field denotes effective server privileges, can_manage_roles primary authority. Delegated admins manage ordinary accounts/invites/media settings/sessions. Demote before deactivation; another delegated admin cannot revoke an admin's sessions. account_role_updated WS only to target's devices. Old tokens do not elevate privileges: current role checked on each request.

### POST /auth/ws/ticket

Bearer required. 200:

```json
{ "ticket": "<32 hex>" }
```

Single-use ticket, 30 seconds, bound to current sid.

## 3. Users

### GET /users/me

```json
{
  "id": 1,
  "username": "alice",
  "last_seen": "2026-12-23T15:00:00Z",
  "show_last_seen": true,
  "notification_level": "mentions",
  "recovery_requested_at": null,
  "recovery_used_at": null,
  "recovery_pending": false,
  "avatar_url": "/media/avatars/users/...jpg",
  "avatar_id": 10,
  "is_admin": false,
  "can_manage_roles": false,
  "status": "работаю"
}
```

### PATCH /users/me

```json
{
  "username": "alice",
  "status": "новый статус"
}
```

Same object as GET /users/me. Reserved administrator username: adopting it or renaming primary returns 403; 409 name taken.

### Personal notification preferences (0.9.29)

- GET /users/me/notifications and notification_level in GET /users/me: null means no stored choice (client local preference/all), all, mentions (DMs and mentions), off.
- PATCH /users/me/notifications {"level":"mentions"} changes own only; if_unset:true atomically imports legacy local choice only when server unset. Response is actual notification_level.
- GET /users/me/dnd, PATCH /users/me/dnd (0.9.56): private timed silence. PATCH {"minutes":30}, strict integer 0–10080; 0 clears. Server computes absolute UTC expiry. Response {"dnd_until":"<ISO UTC>" | null,"dnd_server_time":"<ISO UTC>"}, private, no-store. Owner profile only; update event only to actor devices. 20 changes/min. Expiry uses the server clock in the client; notification level, mute, delivery and unread stay unchanged.
- PATCH /users/me/dnd/schedule (0.9.57): private daily quiet hours. JSON {"schedule":{"start_minute":1320,"end_minute":480,"timezone":"Europe/Amsterdam"}}, integer minutes 0–1439, distinct start/end, server-validated IANA zone. {"schedule":null} disables only the schedule. Response dnd_schedule and dnd_server_time, private, no-store; GET /users/me/dnd and the owner profile also carry dnd_schedule. 20 changes/min, actor-only refresh. Start inclusive, end exclusive; overnight, DST and independent timed DND are accounted for without writes at boundaries.
- PATCH /chats/{chat_id}/notifications {"muted":true} changes own membership setting, 404 outsider; same if_unset. Response/chat list notifications_muted null means legacy local/default false.
- notification_preferences_updated (user_id) and chat_notification_updated (chat_id) WS only to affected user's devices. Settings do not affect history, access or unread counts.

### GET /users/directory?q=&cursor=&limit=50

Current organization's authenticated directory, order by username, q optional up to 64, limit 1–100, cursor from next_cursor. Response {"users":[{"id":2,"username":"bob","avatar_url":null}],"next_cursor":null}. Excludes self and either direction of blocking. Browsing does not create contacts/chats.

### GET /users/search?q=<string>

Case-insensitive username substring excluding self and blocked relations. Response array:

```json
[
  { "id": 2, "username": "bob", "avatar_url": null }
]
```

### DELETE /users/me

204. Deletes account and related records by cascade; physical files removed after commit.

### Avatars

| Method | Path | Response |
|---|---|---|
| POST | /users/me/avatar | 201 {id,url,size} |
| GET | /users/me/avatar | {id,url,created_at} or 404 |
| GET | /users/me/avatar/history | array {id,url,created_at} |
| DELETE | /users/me/avatar/{avatar_id} | 204 |
| GET | /users/{user_id}/avatar | {id,url,created_at} or 404 |

## 4. Contacts

### GET /contacts

Response array:

```json
[
  {
    "id": 5,
    "contact_user_id": 2,
    "avatar_url": null,
    "username": "bob",
    "status": "accepted",
    "has_unread": false,
    "is_online": true,
    "last_message": null
  }
]
```

### GET /users/me/blocked (compatible alias GET /contacts/blocked)

List of users blocked by the current user: [{"user_id":2,"username":"bob"}]. Does not reveal other users' blocks or require DMs.

### POST /users/{user_id}/block and DELETE /users/{user_id}/block

Idempotent personal block/unblock, 204. No contact/conversation required or created. Prevents new DMs and contact links in either direction, without changing shared channels or prior history access. Mutual blocks independent. Legacy /contacts/{id}/block and /unblock remain for contacts.

### POST /contacts

```json
{ "username": "bob" }
```

201 {id,contact_user_id,username}. 404 missing user, 400 self, 409 already contact.

### DELETE /contacts/{contact_user_id}

204 deletes both contact rows. 403 if other side blocks contact.

### POST /contacts/{contact_user_id}/block and /unblock

204. Compatible route requires existing contact and changes only caller's directional user_blocks record; does not create contact.

## 5. Chats

### POST /chats/direct

```json
{ "user_id": 2 }
```

201 {id,type,created_at}; returns existing direct chat when present.

### POST /chats/direct/messages

First send/continue DM by peer ID: {"user_id":2,"content":"hello","media_id":null,"client_id":"<uuid>"}. client_id required. 201 ordinary sent message including chat_id. Conversation, internal contact relations if missing, and message created in one transaction. Validation/ACL failure creates no empty conversation or relation. Retry with same client_id returns same message; blocked/pending relations cannot be bypassed. Legacy POST /chats/direct and normal send remain supported.

### POST /chats/group

```json
{
  "name": "Команда",
  "member_ids": [2, 3]
}
```

201 {id,type,name,created_at}; creator becomes admin; nonexistent member 404.

### GET /chats/

```json
{
  "chats": [
    {
      "id": 7,
      "type": "direct",
      "name": "bob",
      "avatar_url": null,
      "last_message": "привет",
      "last_message_id": 100,
      "last_sender_id": 2,
      "last_incoming_id": 100,
      "read_through": 99,
      "peer_read_through": 98,
      "last_msg_media_id": null,
      "updated_at": "2026-12-23T15:00:00Z",
      "is_online": true,
      "has_unread": false,
      "other_user_id": 2,
      "hidden": false,
      "notifications_muted": false,
      "contact_status": "accepted",
      "status": "онлайн"
    }
  ]
}
```

Groups other_user_id=null, peer/contact fields absent. peer_read_through only mutual contacts; has_unread based on read_through.

### PATCH /chats/{chat_id}/visibility

{"hidden":true} hides DM only for initiator; false unhides. 204, 404 outsider, 400 group. hidden is personal to caller; hidden DMs remain in response for search/recovery. History, rights, attachments, blocks and membership unchanged. Successful new send reopens dialogue for both; retry with same client_id does not count as new message.

### PATCH /chats/{chat_id}/unread

{"unread":true} sets personal manual unread flag for nonempty chat; false removes manual flag only. 200 {"manual_unread_token":"<uuid>" or null}, 404 nonmember, 409 empty history. Each true rotates generation; nonnull token with history implies has_unread:true even if already read. Read position and other users unchanged. chat_updated to initiator's devices only.

Current client sends manual_unread_token with POST /chats/{chat_id}/read: observed UUID on explicit open, null otherwise. Only exact match clears manual flag; stale receipt cannot clear newer flag. Response includes actual token. Legacy clients omitting field and GET mark_read=true retain explicit read semantics; mark_read=false unchanged. Clearing manual flag does not clear genuine unread messages.

### PATCH /chats/{chat_id}/favorite

{"favorite":true} adds DM/group/channel to personal favorites; false removes. 204, 404 nonmember. favorite in list is caller-only; devices of initiator get chat_updated. Hidden DM/archive retains value without appearing in active favorites until reopened/restored. History, read receipts, membership unchanged.

### PATCH /chats/{chat_id}/archive

{"archived":true} archives ordinary group (admin) or channel (owner); false restores. 204, 403 insufficient permissions, 404 nonmember, 400 DM. archived in group chat list/channel directory; chat_updated to members. Preserves history, read rights, search, files and receipts. New sends including threads, message edits/deletes, reactions, avatars, metadata, invitation/join and full chat delete get 409. Retry of already successful idempotent send returns original. Leaving, access revoke, role changes and ownership transfer allowed, preserving account deletion/access management. Existing account deletion policy unchanged. Private archive hidden from nonmembers; public archive listed but cannot join before restore.

### PATCH /chats/{chat_id}/name

{"name":"New name"}, ordinary group admin only. 204, 403 member without rights, 404 outsider, 400 DM/channel. Nonempty after trimming; history/membership unchanged, chat_updated to members.

### DELETE /chats/{chat_id}

204. Since 0.9.38, direct chat is safely/reversibly hidden **only for initiator**, like PATCH visibility hidden:true. History, attachments, membership, read position and peer visibility preserved; new message reopens DM. Legacy clients keep successful status but cannot remove others' conversations. Group/channel permanent deletion remains administrator-only (restore archived group/channel first); last attachment reference releases file.

### GET /chats/{chat_id}/media?cursor=<id>&limit=<n>

Chat image gallery:

```json
{
  "media": [{ "id": 100, "url": "/media/2026/12/23/...jpg" }],
  "next_cursor": null
}
```

Up to 100 per page, default 100.

### Group avatars

| Method | Path | Response |
|---|---|---|
| POST | /chats/{chat_id}/avatar | 201 {id,url,size}, group admin only |
| GET | /chats/{chat_id}/avatar | {id,url,created_at} or 404 |
| GET | /chats/{chat_id}/avatar/history | array {id,url,created_at} |
| DELETE | /chats/{chat_id}/avatar/{avatar_id} | 204, admin only |

## 6. Messages

### GET /chats/{chat_id}/messages?cursor=<id>&mark_read=<bool>&limit=<n>&scope=all|timeline

History newest first, default 50. scope=all (default) includes thread replies, scope=timeline top-level only. cursor is exclusive older-than message ID. mark_read=true (default) marks first page read for legacy; modern client normally passes false and posts explicit /read.

```json
{
  "messages": [
    {
      "id": 100,
      "change_version": 1234,
      "sender_id": 2,
      "sender_username": "bob",
      "content": "привет",
      "created_at": "2026-12-23T15:00:00Z",
      "reactions": [{ "emoji": "👍", "user_id": 1 }],
      "reply_to": null,
      "media_url": null
    }
  ],
  "next_cursor": 50,
  "sync_cursor": 1234
}
```

sync_cursor is delivery head at query time; used with /changes.

### GET /chats/{chat_id}/changes?after=<version>&through=<version>&limit=<n>

Changes after after; through upper bound, current head if omitted.

```json
{
  "messages": [],
  "deleted_ids": [90],
  "sync_cursor": 1240,
  "through": 1240,
  "has_more": false
}
```

409 if cursor stale (after above head or through invalid); fetch full history.

### POST /chats/{chat_id}/read

```json
{ "message_id": 100 }
```

```json
{ "has_unread": false, "read_through": 100 }
```

### POST /chats/{chat_id}/messages

The original content is stored unchanged. Web client 0.9.58 renders a safe Markdown subset (bold, italic, strikethrough, lists, code, HTTP(S)/mailto links); HTML and external images remain text. Mention tokens in code, URLs and Markdown links/images do not notify; formatting does not change the HTTP contract.

```json
{
  "client_id": "550e8400-e29b-41d4-a716-446655440000",
  "content": "привет",
  "media_id": null,
  "reply_to_id": 90
}
```

At least one of content/media_id required. 201:

```json
{
  "id": 101,
  "chat_id": 7,
  "client_id": "550e8400-e29b-41d4-a716-446655440000",
  "change_version": 1235,
  "sender_id": 1,
  "content": "привет",
  "created_at": "2026-12-23T15:01:00Z",
  "reply_to_id": 90,
  "reply_to": {
    "id": 90,
    "sender_id": 2,
    "sender_username": "bob",
    "content": "оригинал",
    "media_url": null
  },
  "reactions": [],
  "media_url": null
}
```

Idempotent retry returns same message with deduplicated:true and sender_username (may be null). For new send these fields are absent. History and changes always include sender_username but not chat_id or client_id. 403 membership/contact/block failure; 404 chat/media/reply not found; 409 same client_id different content; 410 repeat after deletion. File size 413 checked on upload, not send.

### DELETE /chats/{chat_id}/messages/{message_id}

204, author only, repeat idempotent.

### PUT /chats/{chat_id}/messages/{message_id}

```json
{ "new_content": "исправленный текст" }
```

Optional `expected_content` is the original editor text. If it changed, the server atomically returns 409 without overwriting it; reactions do not cause a conflict. Older clients without the field still work.

200 {"ok":true}; author only.

### Rich-v1: separate formatted-text contract (schema 48)

`GET /capabilities` (API v1 only, public, `Cache-Control: no-store`) returns `message_content_formats`, `rich_v1_write_enabled` and `rich_v1_limits`. Server `RICH_V1_WRITE_ENABLED=false` by default: rich content remains readable independently of the flag, but new rich mutations are rejected (`409`) until an operator separately enables them. Do not infer server capability from SPA `/version.json`.

Three **explicit** v1 human endpoints (ordinary Bearer, existing ACL/rate limits):

| Endpoint | Body / result |
|---|---|
| `POST /chats/{chat_id}/messages/rich` | `content_format: "rich-v1"`, `rich_content`, required UUID `client_id`; optional `media_id`, `reply_to_id`, `thread_root_id`; `201` |
| `POST /chats/direct/messages/rich` | same, required `user_id`, no reply/thread fields; `201` |
| `PUT /chats/{chat_id}/messages/{message_id}/rich` | `content_format: "rich-v1"`, `rich_content`, `expected_content_revision` (64 lowercase hex); `200` with authoritative content/doc/revision/change_version and mention metadata |

Example send (UUID unique per logical send):

```json
{"content_format":"rich-v1","client_id":"a17c7432-355b-4fc6-a9c2-9fd752a2edfd","rich_content":{"blocks":[{"type":"paragraph","runs":[{"text":"Hello ","marks":[]},{"text":"world","marks":[{"type":"bold"}]}]}]}}
```

Server accepts the typed document only, not client `content`, projection, mention IDs, HTML or arbitrary attributes. Retrying the same client_id with exact canonical doc/format/media/reply/thread returns the same send; even a style-only difference is `409`, deleted send `410`. Rich edit checks content revision under chat lock (stale `409`), independent of reactions; actual style change updates delivery `change_version` even if visible text is unchanged. Editing does not change attachment. Rich edit of Markdown and old edit of a rich row are `409`; **never** convert old messages/drafts or retry rich via Markdown after failure/reload. Old servers may not know new paths (404/405/422), and old request bodies ignore unknown fields—do not add rich fields to old POST. Bot/incoming writes remain Markdown.

**Document and limits.** Sole field `blocks`; `paragraph` with `runs`, `bullet_list`/`ordered_list` with flat `items` of `runs` (ordered `start` strict int 1..999999999), `code_block` with `text` and optional `language` (lowercase ASCII slug). Run = `text` and `marks`; allowed `bold`, `italic`, `strike`, `code`, `link` (`href`, optional `title`). Marks unique, link+code forbidden. Canonical merges adjacent equal runs, sorts marks and drops empty runs; no trim/normalize/merge of blocks/items, spaces, LF, tabs and literal punctuation preserved. No arbitrary HTML, recursion, nested lists, headings, underline, blockquote, tables or external image nodes. No NUL, CR, unpaired surrogates, prohibited controls; strict keys/types, duplicate JSON keys and NaN/Infinity rejected.

| Bound (also `rich_v1_limits`) | Maximum |
|---|---:|
| Visible plain projection, Unicode scalars | 32,768 |
| Canonical compact UTF-8 JSON | 196,608 bytes (192 KiB) |
| Raw HTTP JSON body, checked before parse | 524,288 bytes (512 KiB) |
| Blocks / aggregate list items / raw runs | 256 / 256 / 1,024 |
| Marks/run / raw link runs / eligible mention occurrences | 5 / 128 / 256 |
| href/title/language / JSON depth | 2,048 / 256 / 32 / 16 |

Send requires non-whitespace projection or `media_id`; edit non-whitespace. Only safe absolute `http`, `https`, `mailto`; strict ASCII host (Unicode host in explicit valid punycode), valid IPv4/IPv6/port, no userinfo, relative URLs, whitespace/control/bidi, CRLF in mailto. Invalid value is rejected rather than reinterpreted. Client rechecks URLs, server authoritative. `413` for raw-size overflow, `422` for invalid document; unsupported media type/content encoding rejected. Exact schemas: OpenAPI and [shared golden fixture](../../tests/fixtures/rich_v1.json).

**Reads.** Authorized full history/threads/changes/send+dedup/edit and WS new/edit/replay add only to rich rows `content_format: "rich-v1"`, `rich_content` (canonical), `content_revision`, `rich_mentions`; `content` always **server plain projection**: run text, list items and blocks separated by LF, code text literal; no Markdown markers, inserted bullet/number, code fence/language, hidden href/title. Legacy Markdown stored/returned as before with no new fields. Reply quote = first 120 Unicode scalars of projection + rich marker (no second doc/revision); sidebar/search/pin/saved/mention/thread inbox and bot history receive projection-only/safe existing scalar fields, outgoing webhook text=projection, not JSON/HTML/hidden URL. Machine integration text is not converted to rich. On integrity failure, full read returns generic unavailable content and rich marker without doc/CAS; do not edit or parse as Markdown. Old SPA may visually interpret literal plain-text punctuation as Markdown, exact legacy rendering not guaranteed; strict generated API clients may need schema update. New renderer displays rich doc via fixed tags or literal fallback, never Markdown-parses rich content.

`rich_mentions` are server-derived render-only occurrences `{block,item,start,end,kind,username,user_id?,group?}`, zero-based block/item (`item:null` for paragraph), half-open offsets in Unicode scalars of visible text within block/item. Code block/inline code/link label/bare URL/email excluded; style marks alone do not suppress mentions. Existing membership/block/active/max100 recipients, admin-only group/rate limits and safe exact-token scan remain. Edit cannot introduce new group mention; hidden href/title not searchable or mentioned. Rich outgoing trigger is first visible normal-paragraph token, not list/link/code; existing scope/ACL unchanged.

**Payload pagination.** At most 8 full rich documents per authorized HTTP response (conservative maximum cost, Markdown consumes no rich budget); root reserves a slot, directory root+last reply is atomic pair. History/thread page may be shorter than `limit`, `/changes` admits exact ascending delivery prefix including missing/deleted IDs, fixed `through`. Never truncate a document or infer EOF from row count: `next_cursor` / `has_more` / `sync_cursor` authoritative. WS replay chunks of at most 8 docs, per-socket pending rich+in-flight cap 8 and total queue 100; overflow closes socket, durable changes restores state. ACL/session checks not weakened. See [architecture](ARCHITECTURE.md) and [security](SECURITY.md).

## 7. Group members

### GET /chats/{chat_id}/members

```json
{
  "members": [
    { "id": 1, "avatar_url": null, "username": "alice", "role": "admin" }
  ]
}
```

### POST /chats/{chat_id}/members

```json
{ "user_id": 3 }
```

201 JSON null; group admin only, 409 already member, 404 missing user.

### PATCH /chats/{chat_id}/members/{user_id}/role

{"role":"admin"} or {"role":"member"}, 204. Ordinary-group admin only. Last admin cannot be demoted/removed or leave group without management (409). Channel ownership transferred separately, not this route. Change refreshes group state on other devices.

### DELETE /chats/{chat_id}/members/{user_id}

204. Admin may remove another ordinary member; user may leave. Ordinary-group admin can leave only with another admin remaining. Demote another admin before removal. Channel owner must transfer ownership first (409); direct chat 400.

## 8. Reactions

### POST /chats/{chat_id}/messages/{message_id}/reactions

```json
{ "emoji": "👍" }
```

201 {"ok":true}, custom sticker :shortcode:. Up to 20 distinct reactions per user/message, unknown shortcode rejected. Repeat idempotent without extra delivery version.

### DELETE /chats/{chat_id}/messages/{message_id}/reactions/{emoji}

204.

## 9. Media

### POST /media/upload

multipart/form-data, file field. 200:

```json
{
  "id": 55,
  "url": "/media/2026/12/23/abc...jpg",
  "original_name": "photo.jpg",
  "size": 123456
}
```

413 exceeds the active upload limit, 415 not image, 400 corrupt file.

### GET /media/poster/{path} and POST /media/poster/{path}

Optional poster for MP4/WebM up to 20 MiB. `path` is the private logical URL without `/media/`. GET returns `image/jpeg` with `private, no-store` under the exact video ACL, or 404. POST accepts multipart `file` (JPEG up to 64 KiB and 320×320 px) from the uploader of an accessible logical reference only, idempotent 204. The server validates and re-encodes one raster, never decodes video. One poster per physical blob, counted in quotas and cascaded on last-reference deletion; original bytes unchanged. Historical records without a physical blob keep playback and download but do not get a poster.

### POST /media/files

General attachment upload, same file field, response, limits and quotas. PDF, UTF-8 txt/md/csv/json/log, ZIP/Office/OpenDocument, 7z/gz, MP3/MP4/M4A/WebM/OGG/WAV supported. Extension/basic signature check is not antivirus. HTML/SVG/executables blocked. Stored under opaque .bin filename without original name in URL. Download as application/octet-stream with Content-Disposition: attachment, not unpacked or rendered as active content.

History, reply, threads, REST send/change and WS events for ordinary files include attachment:{"url":"/media/…bin","name":"report.pdf","size":12345}; legacy media_url retained. Gallery images only; image processing and cache remain unchanged.

### POST /media/reuse (0.9.52)

Authenticated SHA-256 preflight for original bytes; no file body. JSON:

```json
{"kind":"file","raw_sha256":"<64 lowercase hex characters>","raw_size":12345,"original_name":"report.pdf"}
```

For kind image, also provide image_mime: image/jpeg, image/png, image/gif, image/webp or image/heic (canonical MIME from signature). File kind omits MIME; filename extension is validated. raw_size is a positive integer under the active upload cap. 200 {"media":null} for a miss, mismatched profile/size, another user's or inaccessible upload; a hit returns {"media":{...}} with the multipart response contract and a new logical attachment record. Cache-Control: private, no-store. Only previously uploaded and currently accessible content owned by the account is eligible; client SHA is a hint and never creates new bytes. Browsers without WebCrypto (plain HTTP LAN), misses or older servers lacking the route use multipart; the server computes SHA itself. 120 lookups/min per account; a hit also counts against the shared upload rate budget and logical quota. 413 limit/quota, 415 unsupported type, 422 invalid payload, 429 throttled, 503 stored attachment unavailable. Uncertain network errors do not automatically retry with multipart.

### GET /media/{path}

Serves file. Bearer required except public static /media/emojis/*. ACL:

| Path | Access |
|---|---|
| /media/YYYY/MM/DD/... | Chat member for live message reference; uploader if still unattached |
| /media/avatars/users/... | Owner any avatar; other authenticated users current only |
| /media/avatars/chats/... | Chat member |
| /media/emojis/... | Public |

After the last live message reference is removed, its logical attachment is reclaimed. Physical blob deletion is deferred until the last logical reference; independent attachments remain, subject to general TTL. Physical /media/blobs/* paths are not public API URLs. Unattached expiration MEDIA_UNATTACHED_TTL_HOURS (24h); general MEDIA_TTL_DAYS (365d) applies to older attached files too, separate from orphan detection. Protected response Cache-Control: private, no-store and X-Content-Type-Options: nosniff.

## 10. Custom stickers

### GET /emojis/

```json
{
  "emojis": [
    { "id": 1, "shortcode": "cat_dance", "url": "/media/emojis/cat_dance_ab12cd34.gif", "can_delete": true }
  ]
}
```

### GET /emojis/{shortcode}.png

Image, no auth.

### POST /emojis/

multipart/form-data shortcode,file. 201 {id,shortcode,url,can_delete}. 512 KiB, PNG/GIF/WebP/JPEG, shortcode letters/digits/_ up to 30. Max dimension 2048px, animation 250 frames and aggregate 20MP. EMOJI_MAX_COUNT (1000), EMOJI_USER_MAX_COUNT (100, 0 disables personal quota).

### DELETE /emojis/{emoji_id}

204 uploader or admin. Ownerless stickers before migration19 or after owner deletion admin-only. Unauthorized 403; can_delete reflects permission.

## 11. Administration

### GET /admin/storage

Any administrator. Sample cached for 30 seconds; no paths or individual user data: `sampled_at`, `database_bytes`, `attachment_bytes` (physical bytes), `logical_attachment_bytes` (logical bytes), `deduplicated_bytes` (savings), `attachment_count` (logical rows), `avatar_bytes`, `disk_total_bytes`, `disk_used_bytes`, `disk_free_bytes`. Filesystem fields are null if unavailable. Accounted attachments and avatars match the quota, excluding stickers and orphans. Do not add database size to filesystem usage. Live settings: `max_upload_mb`, `hard_max_upload_mb`, `storage_limit_mb`, `user_limit_mb`, `min_free_mb`, `ttl_days`, `unattached_ttl_hours`. 12 requests per minute per administrator.

### GET /admin/storage/orphan-report (0.9.54)

Any administrator, explicit check only, Cache-Control: private, no-store. Aggregate sampled_at, scanned_entries, partial; *_files/*_bytes pairs for orphan, quarantine, purge_eligible, quarantine_referenced; separate expired_live_count, expired_live_logical_bytes, inactive_eligible_count, inactive_eligible_logical_bytes. No file names, paths, owners or contents. Retention is separate, and logical bytes do not equal reclaimable physical bytes. Bounded by 10,000 filesystem entries, 1,000 candidates, 1.5 seconds of scanning and bounded database work. partial:true at scan limits; 503 on failure. 4 checks/min per admin and 6/min across the server, 429 if exceeded. Read-only; use CLI for a complete report. No report authorizes deletion.

### POST /admin/storage/orphan-preview, POST /admin/storage/orphan-execute (0.9.55)

Primary administrator only. Preview {"action":"quarantine"} (quarantine, restore, purge). Response action, ticket (opaque and short-lived or null), expires_in (300 seconds), count, bytes, partial. At most 100 server-selected files per batch; quarantine and restore/purge scan distinct areas. A partial zero result does not mean the whole volume is clear. No paths or filenames.

Execute {"action":"quarantine","ticket":"<preview ticket>","confirm":true,"password":"<current password>"}. Same account and session; recheck current password, permissions and Redis session generation, atomically consume single-use ticket, shared advisory lock, recheck references and root/parent/inode/size/mtime/ctime. Move/restore use atomic Linux renameat2 no-overwrite; no unsafe fallback. Purge only unreferenced files quarantined for ≥7 days. Attached-message TTL unchanged.

Response action, operation_id, partial, processed, processed_bytes, protected, changed, conflicts, unsupported, errors, needs_reconciliation, unprocessed. Partial result if entries were skipped or preview was bounded. 400 wrong password; 403 rights; 409 storage busy (preview not consumed); 410 expired/used/different session; 429 rate limit; 503 unavailable or uncertain outcome. Never retry an uncertain outcome automatically; run a new report. Preview 4/min per admin and shared diagnostics 6/min; execute 5/5 min. Private, no-store responses. Logs contain only operation ID, admin ID, action and aggregate counters.

### PATCH /admin/storage-policy

Primary administrator only, body `{"max_upload_mb": 10}` or `{"max_upload_mb": null}` to restore the installation default. Integer 1 through `MEDIA_MAX_UPLOAD_MB`, cannot raise the ceiling; 200 response with `max_upload_mb` and `max_upload_bytes`. Shared across workers for new attachments and avatars and retained in normal backups. 10 requests per minute per administrator.

Authenticated GET /media/policy returns the same two fields for any user. The client checks before uploading, while the server independently validates actual bytes. If the policy cannot be retrieved, uploads fail closed; the separate sticker limit remains.

### GET /admin/media-settings

```json
{
  "quality": 55,
  "max_size": 1024,
  "colors": 64,
  "ttl_days": 365,
  "max_upload_mb": 20
}
```

### PATCH /admin/media-settings

```json
{ "quality": 70, "max_size": 1280, "colors": 96 }
```

204; the GET field max_upload_mb is the active limit. Redis overrides quality and max_size apply to new images without restart. colors (8–256) legacy compatibility, no effect on present JPEG/GIF processing. quality 1–95, max_size 64–4096.

## 12. WebSocket

### Connecting

1. POST /auth/ws/ticket with Bearer → ticket.
2. wss://<host>/api/v1/ws?ticket=<ticket> (legacy /ws).
3. Server atomically consumes ticket (GETDEL), checks session_active then accepts.
4. Invalid ticket or revoked session rejects handshake (typically HTTP 403, WS close code 1008).

### Heartbeat

Send text ping:sync every 20 seconds; server responds:

```json
{ "type": "pong" }
```

35 seconds without frames closes connection. Client considers connection lost if no pong within 10 seconds.

### Server events

Machine-readable JSON Schema 2020-12 GET /ws/schema.json (public/no token) or /api/v1/ws/schema.json. OpenAPI describes HTTP; separate WS schema describes current server JSON frames. Client sends text heartbeat only; state-changing commands are HTTP.

| type | Fields | Meaning |
|---|---|---|
| new_message | id,chat_id,sender_id,sender_username,content,created_at,media_url; optional sender_is_bot,attachment,thread_root_id,mentions,group_mention; live change_version,reply_to and optional private group_mentioned flag; replay replay:true | New message |
| thread_updated | chat_id,root_id,reply_count,change_version | Thread reply count |
| thread_follow_updated | chat_id,root_id | Personal follow/read change |
| message_edited | change_version,chat_id,message_id,content; optional mentions,new_mention_user_ids,group_mention | Edit |
| message_deleted | chat_id,message_id | Deletion |
| reaction_update | change_version,chat_id,message_id,reactions[] | Reaction change |
| chat_read | chat_id,message_id | Own read position |
| messages_read | chat_id,message_id | Peer read through |
| group_member_added | chat_id,chat_name | Joined group |
| member_removed | chat_id,chat_name | Removed from group |
| chat_deleted | chat_id | Chat deleted |
| user_online / user_offline | user_id | Contact presence |
| contact_updated | user_id | Relation change; initiator only, refresh contacts/chats |
| contacts_online | user_ids[] | Current online contacts |
| profile_updated | user_id | Profile update |
| chat_updated | chat_id | Chat or personal setting update, according to operation |
| pins_updated, chat_notification_updated | chat_id | Shared pins or personal notification preference |
| presence_privacy_updated,saved_messages_updated,notification_preferences_updated,account_role_updated | user_id | Privacy/bookmarks/notifications/role |
| password_recovery_requested,password_recovery_used,password_recovery_cancelled | user_id | Private recovery event to owner's devices only; no code/password |
| resync_required | — | Pub/Sub reconnect, sync needed |
| pong | — | Heartbeat reply |

Server closes socket on session revocation; revoke is an internal Redis notification, not public frame. Direct pong only to sending socket. contacts_online may also arrive on heartbeat (including empty list).

replay:true indicates offline-inbox rather than fresh delivery; no change_version/reply_to but thread_root_id for thread replies. Retrieve full data via HTTP. Client ignores replay when it already has sync_cursor and uses /changes.

### Offline inbox

For offline recipient new_message ID is retained in ws:pending:{user_id} (50 max, 5 minutes TTL). On connect server loads DB rows and rechecks membership/message deletion, then sends replay:true.

### Resynchronization

Pub/Sub reconnect broadcasts resync_required. Client sync.refresh() reloads chat list and asks /changes from sync_cursor. On 409 stale position, full history snapshot.

## 13. Threads

Thread is not plain reply_to_id quote. Thread reply is an ordinary same-chat message with immutable thread_root_id. Existing ACL, attachments, reactions, delivery, idempotency and deletion rules apply. Attachment stays private. Start thread only from existing top-level message of same chat; no nested threads. Anchor remains after deleting root or its author so other replies survive.

```json
{"content":"Ответ в треде","client_id":"550e8400-e29b-41d4-a716-446655440000","thread_root_id":100}
```

Send using POST /chats/{chat_id}/messages. thread_root_id is part of idempotence; same client_id/different root returns 409. Separate reply_to_id remains quote. HTTP/WS includes thread_root_id for replies and thread_reply_count (possibly 0) for root with thread. Existing messages don't automatically gain fields.

| Method | Path | Result |
|---|---|---|
| GET | /chats/{chat_id}/threads/?cursor=<root_id>&limit=<n> | {threads:[{root_id,root,last_reply,reply_count}],next_cursor}, live replies only; root may be null |
| GET | /chats/{chat_id}/threads/{root_id}/messages?cursor=<id>&limit=<n> | {root_id,root,messages,next_cursor,reply_count}, replies newest first; root:null if removed |

Both require membership; other-chat roots inaccessible. root may have no replies yet. limit 1–100 default 50. Reading thread HTTP does not auto-update read position; chat /read remains shared chat position. scope=timeline excludes replies; /changes and WS retain both with metadata. thread_updated on reply-count changes; root gets new delivery version for recovery by /changes.

### Personal thread follows

| Method | Path | Result |
|---|---|---|
| PATCH | /chats/{id}/threads/{root_id}/follow | {"following":true} or false; 204, member only |
| GET | /threads/following?cursor=<id>&limit=<n> | Own follows ordered by last activity |

Follow before first reply allowed; anchor remains valid after root removal with live replies. Other-chat root/nonmember 404; using thread reply as root 400. thread_follow_updated(chat_id,root_id) only initiator's devices; no change to message or delivery version. following in thread list/history. Inbox fields chat_id,root_id,chat_name,root_preview,root_has_media,last_preview,last_has_media,sender_username,last_message_id,created_at,reply_count; previews 240 chars, removed root null. next_cursor is final item's activity ID descending, limit 1–100. Follow cascades with membership; departed member sees no preview and rejoins without old follow. Archive allows individual follow/read, not sending. Reading inbox doesn't auto-mark. New reply auto-follows current members: live root author, reply author, mentioned members; editing follows newly mentioned members. Auto-follow only creates absent preference, never undoes explicit unfollow; idempotent retries unchanged, notification to affected users only.

POST /chats/{chat_id}/threads/{root_id}/read {message_id} accepts only live reply in thread by current member; returns {following,read_through}. Monotonic position, private thread_follow_updated, no change to shared chat position. Reading unfollowed thread does not subscribe; explicit unfollow retains read position for mentions. History read_tracked indicates personal record, inbox includes unread_count (live replies by others past position), read_through; thread history also returns position. Old/explicit new subscriptions start at last reply, auto-follow on send includes new reply. GET /chats/ last_timeline_incoming_id and timeline_has_unread concern main timeline/manual flag only; legacy last_incoming_id,has_unread,read_through remain compatible.

**Permalinks.** GET /chats/{chat_id}/messages/{message_id}/location returns only {chat_id,message_id,thread_root_id} for existing live message and current member; other-chat, absent/deleted message or nonmember uniformly 404. Deleted-root reply keeps thread_root_id anchor. No content decryption or read, membership, visibility/follow changes. Client URI fragment #message/<chat_id>/<message_id>, no token/text. Verify after login; public channel also requires membership.

**Last seen.** Direct chats/contacts add last_seen_at ISO 8601 or null, revealed only to mutual contacts if permitted and offline; either-direction block hides it. GET /users/me show_last_seen, PATCH /users/me/presence strict {show_last_seen:boolean}, personal setting default true. presence_privacy_updated contains only user ID, not time/preference. Timestamps updated on actual connect/disconnect and at most once/min per active device; crash may leave up to roughly a minute of approximation. Legacy own-profile last_seen was updated by profile edits, not used as actual presence.

**Saved messages.** GET /saved/?cursor=<id>&limit=<n> personal {messages,next_cursor}, monotonic bookmark ID by save time, 1–100 default 50. Fields id,chat_id,message_id,thread_root_id,chat_name,sender_username,content_preview,has_media,saved_at; preview <=240 chars, decoded current text at read, no content copy. GET /chats/{chat_id}/messages/{message_id}/saved checks status; PATCH {saved:true|false} idempotent; {saved}. Other/inaccessible/deleted messages or nonmember 404. saved_messages_updated owner devices only; cascades membership loss/message delete, personal bookmarks allowed in archive.

**Pinned messages.** GET /chats/{chat_id}/pins?cursor=<id>&limit=<n> common member list up to 50 pins, {messages,next_cursor,can_modify}. Entry ID, chat/message/thread root, message and pin author, preview <=240 chars, attachment presence, pin time. GET /chats/{chat_id}/messages/{message_id}/pinned and PATCH {pinned:boolean} return {pinned,can_modify}. Only current members modify active chat; blocked DM peers cannot change common pins. Archive read-only (409 mutation). Repeat idempotent even at cap, new pin over 50 returns 409. Message deletion removes pin; departure of pinner preserves others' history. pins_updated chat ID to members only.

**Chat files.** GET /chats/{chat_id}/files?q=<name substring>&cursor=<message_id>&limit=<n> live attachments including replies. {files:[{message_id,thread_root_id,sender_username,created_at,attachment:{url,name,size}}],next_cursor}, message ID descending, 1–100 default 50, q <=128 case-insensitive literal filename. Reused attachment shown once per message; images remain in media gallery. Membership required; metadata only, download via protected media route.

## 14. Channels

Channel uses same chat_id and membership ACL as group. /chats/ retains type:"group" plus channel:{slug,visibility,description}; ordinary group doesn't include channel. Messages/history/reactions/attachments/members/WS use /chats/{id}/... requiring membership including public channel. Public means description and self-join, not public history/media.

| Method | Path | Result |
|---|---|---|
| GET | /channels/?cursor=<id>&limit=<n>&q=<string> | {channels:[...],next_cursor:null or ID}; public channels plus own private memberships |
| POST | /channels/ | 201 create, creator owner/admin |
| GET | /channels/{id} | Accessible channel metadata; hidden private 404 |
| PATCH | /channels/{id} | Owner only, update name/description; metadata response |
| POST | /channels/{id}/join | Public join idempotent; hidden private 404 |
| DELETE | /channels/{id}/membership | 204 leave; owner must transfer ownership/remove channel first (409) |
| PATCH | /channels/{id}/ownership | {user_id}, only owner transfers to existing member |

Create:

```json
{"name":"Инженеры","slug":"engineering","visibility":"public","description":"Командный канал"}
```

Response/list item:

```json
{"id":42,"name":"Инженеры","slug":"engineering","visibility":"public","description":"Командный канал","created_at":"2026-12-25T09:00:00+00:00","role":"admin"}
```

role admin (owner), member or null (public, not joined). Lower ASCII slug 3–64 chars, digits/hyphens internally, unique only among public (409 conflict). Private names can repeat so public create does not disclose hidden ones. cursor/limit follow common defaults 50, 1–100, descending ID. Private channel invite via POST /chats/{id}/members (administrator only), removal/other actions same group ACL. Before account deletion transfer ownership/delete owned channels; former owner becomes ordinary member after transfer. Visibility/slug immutable. Optional q <=128 case-insensitive name, slug, description, supports #slug; normal visibility/pagination. PATCH {"name":"New name","description":"Description"} with at least one, empty description permitted. Other fields forbidden; accessible but not owned 403, hidden 404. chat_updated to members.

## 15. Mentions

@username (case-sensitive) or @{Name with spaces} resolves only current chat members excluding sender; email/URLs/code blocks/inline code not parsed. @all has no special mass action. Up to 100 resolved mentions per message; old messages not backfilled.

**Groups and channels.** Only an active human chat admin may send `@channel` to eligible members or `@here` to the subset with at least one unexpired Redis WS lease at send time. Excludes sender, bots, inactive users and blocks in either direction. No broadcast in DMs. `@{here}` and `@{channel}` always name individual users. Repetition and overlap with a personal mention create one inbox item. Normal thread auto-follow rules respect explicit unfollow. Muting notifications does not remove inbox entries.

Missing permission: `403`. Mixing both tokens or exceeding 100 other members before filtering: `400`, never a partial broadcast. After ordinary authorization and idempotency checks, both tokens share Redis fixed windows: 3 attempts per sender across chats per 60 seconds, then 1 per chat across admins per 60 seconds. A chat rejection consumes a sender attempt. `429` includes `Retry-After`; ordinary write limits still apply. Empty audiences count. Presence failure never falls back to `@channel`.

`group_mention: "here" | "channel"` on send, history, changes and WS identifies the kind, never the audience. Only targets receive `group_mentioned: true` on live `new_message`; account and chat notification settings still apply. Neither `client_id` retry, edit nor replay recomputes the audience. Leaving removes group entries even after rejoining. Editing may keep or remove the token (`message_edited.group_mention: null` on removal), not add or replace it (`400`). Historical personal tokens never become broadcasts.

Store ID and spelling on mention. Editing remaining text after rename doesn't retarget preserved mention to old name's new owner. Removing tokens deletes mentions. Optional mentions:[{user_id,username}] in history, send response, changes, new_message/replay. message_edited on mention change includes mentions (possibly []) and new_mention_user_ids for notifications. Retry doesn't generate new alert.

| Method | Path | Result |
|---|---|---|
| GET | /chats/{id}/mentionable?q=<string>&limit=<n> | [{user_id,username,token}], eligible peers; 1–50 default 20. `include_groups=true` adds allowed suggestions like `{user_id:null, username:"here", token:"@here", group:"here"}` within the same limit. |
| GET | /mentions/?cursor=<message_id>&limit=<n> | {mentions:[{message_id,chat_id,chat_name,sender_id,sender_username,content_preview,created_at,thread_root_id,read}],next_cursor}, own accessible mentions |

Membership checked each query; leaving private channel hides its mentions. Deleted messages excluded. read compatible with shared read position and personal thread reply position. Pagination 1–100, default 50.

## 16. Message search

POST /search/messages (Bearer, JSON), e.g. {"q":"discussion","chat_id":42,"limit":30,"cursor":null}. Search text and filenames in accessible messages including threads. No chat_id searches caller's memberships; with ID specific chat. Case-insensitive Unicode matching, query up to 128, results 1–100. Optional sender (username substring optional @), since/until ISO 8601 timezone required (since inclusive, until exclusive), attachment any/image/file/none. Filter-only or specific-chat-only search allowed, empty query without filters rejected. SQL metadata filter precedes bounded decryption; filename search doesn't read file contents; no plaintext search index. No unauthorized/foreign-chat or deleted results.

Response results (message_id,chat_id,chat_name,sender_id,sender_username,excerpt,created_at,thread_root_id), next_cursor,scanned. At most 250 examined rows/request; empty page may still have next_cursor. Same query/cursor until null; 40 requests/min per user, 429 Retry-After.

## Rate limits

Atomic Redis counters: login 5/min per IP/username pair, 30/min username, 60/min IP; registration 300/min IP; WS tickets 60/min/user; file/avatar uploads 120/min/user; stickers 20/min/user; search 40/min/user. 429 includes Retry-After. Shared message write limit described below.

## Identifier bounds

PostgreSQL INTEGER entity IDs and history cursors positive 1…2147483647; BIGINT delivery versions 0…2⁶³−1. Invalid 422 before DB query. Group creation at most 1000 initial IDs (not total membership cap).

## 17. HTTP error meanings

| Code | When |
|---|---|
| 400 | Bad request, invalid invite, self-contact |
| 401 | Missing/invalid token, revoked refresh |
| 403 | Insufficient permissions, nonmember, nonadmin, blocked |
| 404 | Resource missing or inaccessible |
| 409 | Conflict: name taken, existing membership, idempotence mismatch |
| 410 | Retry after message deleted |
| 413 | File too large |
| 415 | Unsupported file type |
| 422 | Pydantic validation |
| 429 | Rate limit |

## Bots and machine tokens (API v1)

Admin creates separate account and tokens: GET/POST /admin/bots, PATCH /admin/bots/{bot_id}/active (active:bool), GET/POST /admin/bots/{bot_id}/tokens, DELETE /admin/bots/{bot_id}/tokens/{token_id}. Lists limit/cursor, bot list q. Issue {"name":"monitoring","scopes":["messages:write"],"ttl_days":30}, 1–365 days, up to 20 active keys per bot. Secret token only returned on creation, later prefix shown. Keep out of URL/repo. Deactivation revokes keys without deleting history.

Add bot as normal channel member. Authorization: Bearer <token> only for following /api/v1 routes:

| Method | Path | Scope |
|---|---|---|
| GET | /bot/chats?limit=50&cursor=... | chats:read |
| GET | /bot/chats/{chat_id}/messages?limit=50&cursor=... | messages:read |
| POST | /bot/chats/{chat_id}/messages | messages:write |

Chat list no message content; history doesn't mark reads. Token works only in memberships including DMs initiated by humans. Send requires UUID client_id, repeat deduplicated. Text <=32768 chars; reply_to_id/thread_root_id need messages:read additionally. Bot cannot create chats/elevate roles/download/upload attachments; history exposes metadata only. 401 invalid/expired/revoked token, 403 missing rights or membership, 429 rate limit. Machine tokens cannot use human authentication or WS.

Example (BOT_TOKEN from secret environment, CHAT_ID from /bot/chats or admin):

```sh
curl -fsS -X POST "$MESSENGER_URL/api/v1/bot/chats/$CHAT_ID/messages" \
  -H "Authorization: Bearer $BOT_TOKEN" -H "Content-Type: application/json" \
  -d '{"content":"Backup completed","client_id":"018f12d0-06f3-7c11-893e-0dee5512d432"}'
```

Use new UUID for each new event, same UUID on retry.

## Incoming webhooks (API v1)

Admin selects group/channel where bot already belongs: GET /admin/bots/{bot_id}/webhook-chats?q=...&cursor=...&limit=30; excludes direct/archived chats. GET/POST /admin/bots/{bot_id}/webhooks (cursor/limit), DELETE /admin/bots/{bot_id}/webhooks/{hook_id} revoke. Create {"name":"Backups","chat_id":123,"ttl_days":30}, 1–365 days, 20 active webhooks max per bot. Full token returned once, list only prefix.

Delivery:

```sh
curl -fsS -X POST "$MESSENGER_URL/api/v1/hooks/incoming" \
  -H "Authorization: Bearer $WEBHOOK_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"event_id":"backup-2026-12-26","text":"Backup completed"}'
```

Simple JSON {"text":"Backup completed"} without event_id accepted. 201 {"id":123,"deduplicated":false}. If event_id omitted/null, **every successful POST creates a new message**, even same text. With event_id, repeat same event_id/text returns same id and deduplicated:true. event_id 1–128 chars, text 1–32768; extra fields forbidden. Source must support simple JSON plus Authorization or use adapter; arbitrary GitLab/Grafana/TeamCity schemas not automatically translated. 401 invalid/revoked/expired key or missing membership; 409 archive or changed text on retry; 410 prior message removed; 429 rate limited. Cannot choose other chat/read history/attach/use normal API. Secret header only, never URL/Git. Removing bot from chat permanently deletes bound hooks, deactivation revokes tokens/hooks, reactivation/rejoining does not restore credentials.

## Outgoing webhooks

Disabled when OUTGOING_WEBHOOK_ALLOWED_HOSTS empty. Admin only creates binding to group/channel where bot member (webhook-chats selector). GET/POST /admin/bots/{bot_id}/outgoing-webhooks and DELETE /admin/bots/{bot_id}/outgoing-webhooks/{hook_id}. cursor/limit list includes allowed_hosts, key status, last result/HTTP status/dropped_count. Create:

```json
{"name":"Backups","chat_id":123,"target_url":"https://hooks.example.org/backup","trigger":"!backup","ttl_days":30}
```

Signing secret token returned only once, unlike incoming key it authenticates events at receiver rather than serving as API credential. Only new human text messages whose first word matches trigger exactly (case sensitive), including threads; bots do not trigger. Recheck membership, activation/expiry/revoke, archive, message existence and current trigger before delivery. Edits use current text; removed command or deleted message cancels delivery.

Receiver accepts HTTPS POST Content-Type: application/json:

```json
{"event":"message.created","delivery_id":42,"chat_id":123,"message_id":456,"sender_id":7,"text":"!backup start","created_at":"2026-12-26T00:00:00+00:00"}
```

Headers X-Messenger-Delivery stable ID, X-Messenger-Timestamp Unix seconds, X-Messenger-Signature: sha256=<hex>. Compute HMAC-SHA256 with signing key over ASCII timestamp, dot and **original body bytes**. Constant-time compare, reject stale timestamps (e.g. >5 minutes), deduplicate delivery_id. 2xx success; 429,5xx and network errors retry up to three attempts with delay; others incl 3xx terminal. In-flight request may finish concurrently with revocation. Receiver response not read/published. Up to 100 pending/running deliveries per webhook, 20 active webhooks per bot and chat, event expiry one hour, terminal outbox records seven days. Overflow drops new matches and increments visible counter. No exactly-once guarantee; receiver deduplicates.

## Shared message modification rate limit

MESSAGE_WRITE_LIMIT_PER_MINUTE (300 default, 30–5000) is per-account budget per 60 seconds for POST /chats/direct/messages, POST/PUT/DELETE /chats/{id}/messages…, add/remove reactions, bot sends and incoming webhooks. Not history/user quota. Devices and bot machine keys share account counter; specific key/IP limits retained. 429 with Retry-After seconds means mutation not performed. Retry same client_id if send outcome unknown; history reads and search use separate limits.

Minimal executable examples: [human client, bot and incoming webhook](../../examples/README.en.md).

## Administrative audit

`GET /admin/audit?limit=30&cursor=<id>` is restricted to the primary administrator, with private no-store, bounded 1–100 cursor pagination and rate limiting. Typed actions, numeric actor/target identifiers and UTC timestamps only; no passwords, credentials, labels, message contents or file paths. Filesystem maintenance records a durable intent before mutation and a separate result referencing the intent ID; an intent without a result means an unconfirmed outcome. SQL rows are protected by a PostgreSQL trigger against UPDATE/DELETE/TRUNCATE (not against a DB superuser). Redis side effects cannot be made atomic with PostgreSQL; compensation and fail-closed checks are used, not a guarantee of transactional rollback.
