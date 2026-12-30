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

A separate pure policy and bounded explicitly-invoked mock dispatch interface cover current
authorization, session validity and durable factor epoch, recipient status, block/mute, self-message,
thread eligibility, DND and mention preferences. Delivery is generic and the
service worker ignores arbitrary payload body/sender/link data.

Before activating closed-app delivery:

1. Select and audit a standards-compliant encrypted Web Push provider
   adapter; configure operator-owned credentials through the normal secret
   management process. Do not send messages until approved.
2. Connect a bounded durable dispatcher to committed message events and
   use the mock-tested server-side eligibility query, refreshing membership,
   mention, read and session state immediately before each external send.
   Recheck the endpoint/provider policy immediately before dispatch.
3. Persist bounded retry and expiration/revocation decisions, deduplicate
   event/device delivery, and prevent stale jobs after logout or revocation.
4. Verify real notification delivery and permission UX on consenting test
   devices across Chromium, Firefox, and iOS installed web app, then enable
   delivery capability only on a deliberately configured server.

No outbound delivery is claimed or enabled in the current candidate.
