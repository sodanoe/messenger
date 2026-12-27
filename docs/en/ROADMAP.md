# Project roadmap after 1.0

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/ROADMAP.md) ([local](../ROADMAP.md))

Goal: a lightweight self-hosted team messenger with an open API, without artificial caps on users or message history. Project code is available under MIT, with attribution retained. One installation serves one organization. Focus on small teams, data control, local networks, simple operations and reliable tests. Keep the modular monolith (FastAPI, React/Vite, PostgreSQL, Redis, WebSocket, Docker Compose). Do not promise features before implementation and verification.

| Stage | Result and readiness criteria |
|---|---|
| 0.6 — Reliability | Safe key/DB backup and restore, QA, health checks, reproducible builds and isolated update verification. |
| 0.7 — API-first | Public /api/v1, independent OpenAPI, migrating own web client initially, HTTP/WS and protected media checks, stable error format, typed success responses (chats, messages, sync), compatibility policy, uniform limit and WS JSON Schema. |
| 0.8 — Installation | Standalone Compose with SPA and API, safe admin initialization, offline mode, local docs; backup/restore and update checked in isolated Docker stacks; HTTPS documented. |
| 0.9 — Teams | Public/private channels, directory, create/join/membership/ownership: server ACL and UI verified; threads with independent history and stable anchors checked with migrations and browser; mention autocomplete and personal inbox including legacy history/threads; encrypted history search with ACL, bounded scan and message navigation; protected attachments/download in timeline and threads. Core 0.9 features complete. |
| 0.9.x — Daily workflows | Small verified releases covering blocking, DM hiding, people directory, role/channel settings, archiving, unread/pins, threads, links, files/filters, drafts and notifications. |
| 0.9.x — Workspace | Mattermost-inspired dense timeline with aligned avatars and no bubbles. Owner removed previous bubbles/style toggle in 0.9.16; independent color themes, desktop/mobile checks. |
| 0.9.x — Integrations | Admin panel, server roles, separate bots/scoped API keys, incoming/outgoing webhooks implemented/tested; simple incoming webhooks and client examples added in 0.9.47. |
| 1.0 — Stable release | Technical gates completed, owner approved the release; extended pilot continues. |
| Planned; approve mockups before implementation | Staged interface review: real mobile-device checks, compact desktop/mobile sidebar mockups, owner approval before coding, confirmed mobile layout fixes, compact navigation and collapsible sections, accessible context actions, accent palettes and visual consistency. Test and release each stage separately; leave API and data model unchanged. Custom categories, drag-and-drop and resizing are deferred. |
| After 1.0 | LDAP/SSO, SDK, expanded permissions and PWA; only if actual demand warrants. |

## Pre-release review

[0.9 review (Russian)](../AUDIT_0.9.md) and [pre-release review (Russian)](../AUDIT_1.0.md).

Core workflows and owner-prioritized improvements were implemented in verified 0.9.x releases. Release 1.0.0 preserves the functionality of 0.9.73 after local/server QA, CI, independent review and the owner’s decision. Extended team pilot, physical Android/iOS checks and new ideas remain separate tasks.

## Completed before 1.0 and follow-up work (2026-12-26)

| Status | Criterion |
|---|---|
| Done | Core functionality, ACL, sessions, channels, DMs, threads, search, attachments, mentions, drafts, roles, bots and integrations; own-password change with session revocation. |
| Done | 0.9.42: 279 Python + 94 subtests, 90 Node, 43 browser scenarios; clean/repeat install, migrations and backup/restore in isolated stacks. |
| Done | 0.9.43: fullscreen desktop/mobile administration, draft/unread preservation, role/navigation. 91 Node and 44 browser scenarios. |
| Done | 0.9.44: unified full emoji picker for timeline/thread reactions and composer; 45 browser scenarios. |
| Done | 0.9.45: safe individual and bulk deletion of completed invites by primary; preservation of accounts, history and active codes verified. |
| Done | 0.9.46: forgotten-password recovery without SMTP, one-use code valid 15 minutes, session revocation; primary admin recovered by interactive operator utility. |
| Done | 0.9.47: code issuance primary-only, private notices and cancellation, simple JSON incoming webhook, client examples. |
| Done; repeated server gate passed | 0.9.48: personal single-use backup codes including for delegated admins; primary administrator remains local-only. Local 296 Python + 100 subtests, 91 Node, 46 browser, isolated backup/restore/update code 0; server 296 + 100 subtests. SMTP and email verification remain optional separate work. |
| Done, 0.9.73 QA | Final documentation and Git structure review: English/Russian versions with language links, updated operational instructions and validated references. |
| Done, technical gate passed | Repeated independent Astra 6.2 review (6.3 unavailable on this account), confirmed risk fixes, migration/restore and full local regression, and classification of security scan findings. 0.9.73 server gate and CI passed; the owner approved the 1.0 tag. |
| Operational follow-ups after 1.0 | Nginx corrected; the live-data PostgreSQL/Redis migration on the working test VPS was completed and verified, both backups retained, isolated synthetic-data restores passed. Extended real-team pilot (suggested 2–4 weeks), physical Android/iOS checks and planned operational secret rotation remain separate tasks. |
| Done, 0.9.50 | Storage/media panel: DB and accounted attachments/avatar sizes, free volume capacity; actual image compression settings, quotas, maximum upload under safe deployment ceiling. Respect API hard cap, multipart overhead, and Nginx; raising ceiling requires memory/concurrent upload controls. |
| Done, 0.9.51–0.9.52 | Per-account media deduplication: separate physical blob and logical attachment with independent ACL, expiry/name; server SHA-256 of original bytes plus transform profile, physical removal only after last reference. Client SHA-256 preflight can reuse own accessible verified upload without transferring bytes; miss uploads original independently hashed by server; client hash not trusted. Do not reveal other users' files, count each logical attachment towards quota. WebCrypto only on HTTPS/localhost; otherwise normal upload. Global cross-account reuse postponed. No mass recompression during migration. |
| Done, 0.9.53 | Rebranding preparation: centralize visible name, PWA metadata, icons, notifications, About and OpenAPI; Messenger remains the default. Preserve storage/session identities, protocols, API, PWA id/scope, Docker/DB/Redis, webhook and domain. Actual renaming and infrastructure migration require the owner's decision. |
| Done, 0.9.54 read-only; 0.9.55, quarantine QA | Separate unattached/expired and orphan diagnostics: preview/report, bounded scan, confirmation, race protection, reversible quarantine. Never remove live references as "orphans"; existing TTL for old attached files explicitly separate. |
| Done, 0.9.57 | Do Not Disturb: timed and scheduled notification suppression without changing delivery/read/unread state. |
| Done, 0.9.58 | Basic Markdown in messages, quotes and threads: bold, italic, strikethrough, lists, inline and fenced code, safe links. No raw HTML or external images; source text preserved. |
| Done, 0.9.61 | Shared formatting toolbar for timeline and thread composer: selection, keyboard shortcuts, mobile Aa; same Markdown and drafts, no new HTML insertion. |
| Done, 0.9.62 | Approved compact sidebar: header, one-row navigation, collapsible sections, unobtrusive actions, counts and narrow-screen layout. No API/schema change. |
| Done, 0.9.63 | Eight color accents independent of theme, local persistence, purple preference migration, accessibility and contrast. No API/schema change. |
| Done, 0.9.64 | Workspace visual tokens, readable hints and message width, calmer thread timeline. No API/schema change. |
| Done, 0.9.65 | Shared timeline/thread composer UI while preserving independent drafts, attachments and send routing, paste/emoji/formatting. No API/schema change. |
| Done, 0.9.66 | Explicit inline MP4/WebM up to 20 MiB through existing media ACL, original download separately; no transcode/API/schema change. |
| Done, 0.9.67 | Fixed nested formatting and links; shared inline editing of own messages, save/cancel. No API/schema change. |
| Done, 0.9.68 | Contiguous sender bands, continuation timestamps on hover/focus/tap, personal mention highlight, nearby message actions. No API/schema change. |
| Done, 0.9.69 | Browser-generated video posters, bounded 64 KiB JPEG, explicit playback, ACL, quotas and cascading lifetime, migration 44. |
| Done, 0.9.59 | @channel/@here: eligible peers only, chat admins, at most 100 others, 1/chat and 3/actor per minute; @here uses presence. |
| Done, 0.9.60 | Bounded administrative audit: primary administrator only, append-only, no secrets, quarantine intent and result. |
| Done, 0.9.49 | Compact ⋯ context menu on conversation/user list rows: hide a DM without opening it, favorite, mute and other applicable actions using existing server ACL; keyboard and mobile accessibility, preserve history. |
| Done, 0.9.70–0.9.72 | Audit fixes, updated stack, MIT and third-party notices. Working test VPS on PostgreSQL 19.0/Redis 8.12.2, data transfer, 1213 media files, backups and normal deploy verified. |
| Done, 0.9.73 | Final UX polish from owner feedback: a single video card with filename/size/download, readable mobile sidebar, native near-tail scrolling; readiness fails closed without the configured owner. Do not add new architectural features. |
| After 1.0 if needed | Optional video compression (currently stored without transcoding). Separate tightly controlled background FFmpeg/ffprobe worker, no network/secrets/root, allowed containers/protocols, limited CPU/RAM/time/disk/duration/resolution and original fallback on failure. With current 20 MiB limit, low priority. No placeholder settings implying nonfunctional feature. |
| After 1.0 | Optional offline TOTP (RFC 6238) for humans. Separate second-factor recovery codes (not password reset), encrypted TOTP secret, reauthenticated setup/disable, short one-time login ticket without issuing access/refresh before second step, throttling and replay protection, session revocation, private notices and audit. Legacy/v1 equally protected, bots continue separate tokens. Admin enforcement requires separate safe-recovery policy, no covert disable by delegated admins. |
| After 1.0 / on demand | Server Web Push for a closed tab, currently no notifications when closed. Media quota and basic operational diagnostics already exist. |
| 1.1.0 — optional visual mode | Shared Markdown editor for chats, threads and inline editing, visual inline styles and links, raw Markdown fallback; desktop/mobile/WebKit browser regression coverage. Code fences and list markers remain visible; undo/redo within the visual mode. Physical devices remain a separate pilot. |
| Done, 1.3.0 | Schema48, canonical rich editor/API/WS, separate encrypted doc + server plain projection. Existing Markdown preserved; `RICH_V1_WRITE_ENABLED=false` remains the distribution default, with separate guarded activation after migration and compatibility gates. |
| Done, 1.3.1 | Seven linked frontend polish stages: profile, security, preferences, sessions, timeline/video, composer and chat header. |
| 1.3.2 | Unified capability-gated rich composer with typed shortcuts, stable image anchors and automatic older history, wide-screen profile close control, draft and retry fixes. |
| Research complete; measurement follow-up | [Redis Streams 8.6+](STACK_RESEARCH_1.0.md) idempotent publishing: measure realtime recovery first, then prototype a bounded ID/version-only invalidation channel only when benefit is demonstrated. Do not replace the existing SQL webhook outbox. PostgreSQL remains the source of truth; evaluate ACL, bounded retention/memory, cleanup/replay, outbox consistency, deduplication and load/fault tests. Do not replace current delivery without measured benefit. |
| Research complete; measurements next | [PostgreSQL 19](STACK_RESEARCH_1.0.md): synthetic REPACK verified, but first measure query plans, bloat and autovacuum. Separate operational runbook; check disk headroom, WAL, locks and load. Do not schedule automatic REPACK without demonstrated need. |
| Prototype tested; do not adopt | [React 19.3 ViewTransition](STACK_VIEWTRANSITION_1.1.md): a local public panel added 19–21 ms to p95 readiness and an active snapshot persisted during urgent close. Keep existing CSS and immediate switching. Revisit only when a specific UX need and measured benefit exist. |

## 1.0.0 readiness criteria

Aim for basic work scenarios of Mattermost, not parity with every edition. One organization and web client are sufficient:

- Employee directory, direct messages without required friends, hiding/reopening without losing history, personal blocking.
- Public/private channels, search, membership, edit, clear roles, archives and restoration.
- Messages, files, reactions, followed threads and unread state, mentions, permalinks, saved/pinned messages, filtered search, drafts and notifications.
- Admin manages invites, accounts, roles and sessions; deactivation preserves history.
- API v1, scoped tokens and webhooks with ACL checks; reliable multi-device operation, clean installation, verified update and backup/restore, docs and agreed license.
- Full QA, security/performance review and trial use by an actual team. Version number alone is not readiness.

Actual releases listed in [CHANGELOG](../../CHANGELOG.md); product version is frontend/src/release.json, displayed in client and /version.json along with SHA. OpenAPI contract v1 and npm build-package version are independent. 0.9.x consisted of small verified releases; 1.0.0 was approved after the final review.

### Release policy after 1.2.0

- `1.2.x` (patch): compatible fixes, optimizations and polish. Batch related work, targeting roughly 20–30 related changes rather than releasing every card. This is a guideline, not a hard minimum.
- `1.x.0` (minor): substantial new functionality, preserving public contract compatibility or providing an appropriate transition. Full rich-text is an example of such a release.
- `x.0.0` (major): a large product transition or incompatible change to a stable public contract, with explicit impact and migration guidance.
- Critical bugs and security vulnerabilities may be released separately without waiting for a batch.
- Verify each task independently; the combined release must pass the full regression, compatibility, security and performance gates, plus migration and restore checks when needed. Only then synchronize the product version, CHANGELOG, tag, artifacts and deployment. Internal commits and verified candidates are not official releases.

Rich-v1 shipped as separate minor functionality in 1.3.0 with guarded write activation. Continue polishing and fixing verified feedback in linked patch releases; physical-device checks remain a separate pilot.

Reference workflows: [channel types](https://docs.mattermost.com/end-user-guide/collaborate/channel-types), [thread notifications](https://docs.mattermost.com/end-user-guide/preferences/manage-your-thread-reply-notifications), [saved and pinned messages](https://docs.mattermost.com/end-user-guide/collaborate/save-pin-messages), [user management](https://docs.mattermost.com/administration-guide/configure/user-management-configuration-settings).

## Principles

- One API for own frontend, third-party clients and bots; enforce authorization on server.
- Do not break stable contracts without migration and compatibility period.
- Preserve history and keys during ordinary updates; test clean installation and recovery, not just lint.
- No internet required for installed-system operation. Offline image import and local Swagger/assets.
- Before a public release, retain the agreed MIT license for project code, third-party notices and rights to included assets.
- Never commit private webhook scripts, secrets, user data or backups.

Calls, native apps, federation, SaaS, multi-organization instances and embedded AI are out of scope for 1.0.
