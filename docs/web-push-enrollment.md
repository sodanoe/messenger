# Web Push enrollment (development-only substrate)

This release does **not** deliver real push notifications to closed browsers.
The normal open-app notification behavior is unchanged. The settings panel
reports background delivery as unconfigured and does not prompt or subscribe.

The authenticated v1 enrollment API provides:

- GET /push/subscriptions: capability and current account's opaque IDs and
  timestamps. No subscription endpoint or encryption keys in the response.
- POST /push/subscriptions: explicit enrollment candidate, disabled by default.
- DELETE /push/subscriptions/{id}: idempotent owner-only revocation.

The candidate requires an explicit enrollment feature flag, a valid P-256
public application key and a subset of the supported exact HTTPS provider
hostnames. No provider network request is implemented. No real credentials
are required for offline testing. The five-per-account device cap is enforced
under the account lock; endpoint uniqueness prevents silently transferring a
browser subscription from one account to another. Sensitive values are held
as owner-bound encrypted data and a keyed endpoint digest. Subscription
records expire after at most 90 days and hourly housekeeping removes expired
records even if enrollment was disabled in the meantime.

An optional durable queue now records only message ID, subscription ID and
its enrollment generation, plus delivery state and bounded lease/retry fields.
It is OFF by default (separate queue flag). On an explicitly configured server
the ordinary message transaction can enqueue an event in an isolated
savepoint: duplicate message/device entries are rejected, maximum 50 eligible
targets per message, 20 pending per device and 10,000 total queue rows.
A try-lock controls the global budget without blocking normal message writes.

A separate pure policy and explicitly invoked single-job mock worker cover
fresh membership, read position, mention snapshots, session validity and
durable factor epoch, recipient status, block/mute, self-message, thread
eligibility and DND. It rechecks the approved destination and subscription
generation immediately before the injected mock provider. Delivery is generic
and the service worker ignores arbitrary payload body/sender/link data.
The worker uses a lease, compare-and-set completion, three-attempt maximum
with bounded delays and automatic expiry; a gone provider result revokes the
matching subscription generation only. Housekeeping removes old terminal rows.
No worker starts in the app, and no real network provider is implemented.

Before activating closed-app delivery:

1. Select and audit a standards-compliant encrypted Web Push provider
   adapter; configure operator-owned credentials through normal secret
   management. Do not send messages until approved.
2. Connect an explicitly enabled, supervised worker loop to the durable
   outbox. Define fairness, metrics, and capacity behavior; the current
   bounded queue may intentionally omit notifications under pressure or when
   a message has more than 50 eligible devices. External delivery is
   at-least-once after crashes, not exactly-once; generic notification tags
   coalesce repeated alerts.
3. Verify real notification delivery and permission UX on consenting test
   devices across Chromium, Firefox, and iOS installed web app, then enable
   delivery capability only on a deliberately configured server.

No outbound delivery is claimed or enabled in the current candidate.
