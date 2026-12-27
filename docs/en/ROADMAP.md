# Project roadmap after 1.0

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/ROADMAP.md) ([local](../ROADMAP.md))

Goal: a lightweight self-hosted team messenger with an open API, without artificial caps on users or message history. Project code is available under MIT, with attribution retained. One installation serves one organization. Focus on small teams, data control, local networks, simple operations and reliable tests. Keep the modular monolith (FastAPI, React/Vite, PostgreSQL, Redis, WebSocket, Docker Compose). Do not promise features before implementation and verification.

## Future work

The actual release history belongs in [CHANGELOG](../../CHANGELOG.md); the [0.9 audit](../AUDIT_0.9.md) and [1.0 audit](../AUDIT_1.0.md) record the historical readiness gates. The current roadmap is not a release commitment.

| Priority / status | Candidate and acceptance gate |
|---|---|
| Next milestone | Pilot with a real small team and physical devices: collect everyday workflows, bugs and feedback, and validate recovery before expanding the feature set. |
| Security | Validate session revocation durability across Redis-only recovery, consistent password policy and old-password verification limits. Plan memory-only access JWT and an offline key-rotation rehearsal with backup protection; never change keys on a live database without a separately verified migration. |
| Ongoing | Polish current workflows from verified feedback; preserve the unified composer and Markdown/rich compatibility. Check physical Android/iOS, keyboard, touch, accessibility, narrow screens and long messages separately from headless browser tests. |
| Ongoing | Measure query tails, storage usage and realtime recovery on disposable synthetic data, not production load. Use [PostgreSQL diagnostics](POSTGRES_DIAGNOSTICS.md) and [realtime recovery](REALTIME_RECOVERY.md); tune only with reproducible evidence, ACL parity and no material regression. |
| After the pilot / conditional | Optional system Web Push while the browser is closed, with explicit external push services, privacy controls and subscription management. |
| Conditional | Optional verified email recovery, WebAuthn and mandatory MFA policy for administrators only with agreed recovery/lifecycle and privacy controls. Current opt-in TOTP is already implemented. |
| Conditional | LDAP/SSO, SDKs, more granular permissions, PWA and custom categories/drag-and-drop/sidebar resizing when justified by real demand. |
| Low priority | Video transcoding only with proven storage/use benefit, bounded isolated FFmpeg worker without network/secrets, resource limits and original-file fallback. |
| Evidence required | Evaluate [Redis Streams](STACK_RESEARCH_1.0.md) for a bounded ID/version-only hint only if current recovery cannot meet a measured goal; PostgreSQL remains the source of truth. No automatic REPACK without justified need and WAL/disk/lock budget; do not adopt [ViewTransition](STACK_VIEWTRANSITION_1.1.md) without a specific measured benefit. |

## Release policy

- `1.x.y` (patch): compatible fixes, optimizations and polish. Batch related work, targeting roughly 20–30 related changes rather than releasing every card. This is a guideline, not a hard minimum.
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

Calls, native apps, federation, SaaS, multi-organization instances and embedded AI are outside the current plan.
