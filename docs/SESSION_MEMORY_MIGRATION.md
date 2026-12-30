# MSG-79 / global 80: access bearer in browser memory
Status: compatibility/design gate; only explicit no-store fetch policy added. No session-state or deployment change in this step.
Baseline: `4157140407b37b93e3bdf1e71e80f1651074e93c`.

## Objective and current contracts

An access bearer must live only in the current page runtime. A browser can resume an existing valid session using the HttpOnly refresh cookie, without requiring the user to type credentials again. Session lifetime, authorization, factor epoch, CSRF/cookie protections and the server's refresh policy are not changed by this migration.

* The current frontend saves `msng_token` in localStorage. It is not merely persistence: authSlice uses it for bootstrap, same-session refresh synchronization, stale-account rejection before protected requests, ownership of draft namespaces and logout cleanup.
* TOTP/password credential attempts capture the old stored token as their baseline. Storage events invalidate ongoing attempts, and Web Locks guard the actual credential commit where supported.
* API refresh is per-page single flight, with same-session comparison and sessionVersion checks before retry. Logout clears local state before the request.
* Current server `POST /auth/refresh` validates the existing cookie and server session/factor state, returns a fresh access token, and does **not** replace the refresh cookie. Do not introduce refresh-cookie rotation during this frontend migration; future rotation must remain a separately reviewed server policy.
* The refresh cookie is HttpOnly, SameSite strict, path scoped to the auth API, Secure when configured. SecurityHeadersMiddleware sends private/no-store for auth and bearer-authenticated responses. Keep these properties.
* Logout currently accepts both the refresh cookie and optional Authorization header; the server can revoke both supplied sessions. It is essential not to issue cookie-bearing logout from a stale account context.
* Existing WebSocket transport requests a short-lived ticket via the authenticated API; keep that interface. Do not put an access bearer in its URL, message events, storage, logs, service-worker cache, or test bridge.
* Cross-tab synchronization is currently dependent on localStorage of the bearer; deleting one setItem call is not a migration.

## Intended design

One source of truth per browser document for the access bearer: auth store. All API and realtime adapters consume that ephemeral value and the current session generation. Same-session refresh must not reset drafts or disturb UI. Verified new session, confirmed logout, revocation and account switch cancel outstanding work and clear identity-specific in-memory state before rendering another account.

Persist at most a non-secret browser session marker: random opaque generation plus state (active/signed-out). It contains no bearer, cookie, password, MFA proof, account ID, or server session ID. It is a sequencing hint only, **never** authorization. Server remains authoritative. Cross-tab events may announce generation/state changes, never credentials. The marker is nevertheless load-bearing for local signed-out intent: if its durable write cannot be guaranteed, the desired reload behavior is not guaranteed. That is a stop-ship condition, not a reason to trust it for authorization. Every sensitive operation checks both its captured in-memory generation and the latest marker before issuing work and before applying results. A different marker invalidates the old attempt even if the visible logical state has returned to the original state.

### Bootstrap and migration

1. Explicit startup state (checking/retry, authenticated, signed-out). While checking, no authenticated chat, profile, WebSocket, notification target or account-specific draft load runs. A terminal 401 shows sign-in. Network, timeout, 429/5xx and malformed success are handled distinctly, with a retry screen; they are not automatic logout or account switches.
2. On updated-client startup, read any legacy stored credential once into page memory only to capture the old session identity. Clear the legacy value under a named origin-wide `messenger:session-transition` coordinator shared with credential commits; the first migration establishes a generation marker before removing the legacy key, and subsequent tabs join the same migration generation instead of treating absent legacy storage as sign-out. The existing `sessionIdentity` (sub/sid comparison) is only a local consistency check; only the refresh response and server validation authorize. Compare an already-known identity to the returned validated response; never rely on decoded local claims as proof; don't copy it to another storage key, log, BroadcastChannel, or URL. With a valid cookie, bootstrap using `POST /auth/refresh` with credentials included and cache disabled. Only commit the result if the response and local generation still match the active attempt and, for an already-known session, the server-confirmed identity matches the expected one. A mismatch never repeats a prior protected write using the new identity.
3. If an old-client tab is still alive and writes the legacy key, new code invalidates stale work and requires that tab to reload; no copying old access values into the new marker. A rolling deployment needs an explicit old-tab/update barrier. Avoid serving a mixture of incompatible bundle versions silently. Confirm real service-worker/update workflow.
4. Existing valid cookie sessions resume without forced logout. If cookies are blocked/missing/expired, no frontend-only design can guarantee continuation after reload. During migration, distinguish this from network failure; do not extend or reissue refresh credentials without authorization. Measure actual impact before approval, and offer normal sign-in fallback for truly invalid sessions.

### Cross-tab, refresh, logout and credential commit

* Combine per-document refresh single flight, opaque generation checks and a supported origin-wide coordination mechanism for cookie-affecting actions. Serialize login/register/final factor exchange and cookie-bearing logout so a late response cannot replace a newer login. Do not retain a lock while a user types a password/OTP. Current stable-cookie refresh does not take this cookie-mutation lock for each network request; before applying its result it must revalidate the captured generation, and migration commits use the coordinator. Keep credential commits bounded, support abort/visible retry for a suspended lock holder, never break a live lock or run unsafe concurrent cookie-changing requests. Future rotating-refresh policy requires separate review. Marker compare/update alone is not an atomic lock, and storage events may be delayed or missed. No silent unsafe fallback on browsers where Web Locks/storage are unavailable: the product must choose an explicitly tested alternative or a documented single-tab flow/server guard, with usable UI.
* Same generation and same server session: refresh updates only the current tab's bearer and keeps account-scoped state. Other tabs can independently refresh on demand. The cross-tab event carries generation/state, not the new bearer.
* A signed-out tab may explicitly sign in, subject to the same coordination. Revalidate generation when submitting delayed proof and before committing response. Existing exact late-session cleanup remains bearer-only and must never mutate the newer session's cookie. Do not assume JavaScript can undo an already-applied Set-Cookie; server/browser coordination is a release gate.
* Explicit logout publishes/persists a non-secret signed-out marker first, purges the former account's draft state according to the existing policy, and invalidates operations. If server logout is temporarily unavailable, do not automatically bootstrap into the same cookie on reload. If storage is unavailable or the signed-out marker cannot be committed, an unambiguous server-backed recovery mechanism or a deliberately approved degraded UX is required; the full no-revival invariant cannot be claimed. Test marker write failure, browser eviction/storage clear and network failure together. Retrying remote logout must be conditional on the marker/current account still matching the captured generation; never revoke a newer account. Explicit login changes the marker only on a verified successful credential commit. A stale tab's local cleanup must not clear current session state belonging to another tab.
* Password reset/change, TOTP enable/disable/recovery, account disable, session revocation and websocket revoke all go through the same transition rules. Guard profile/media/chat requests after session changes. A tab restored via BFCache or visibility change must recheck generation before resuming transport or displaying stale account state.

## Rollout plan and measurement

1. **This step:** audit and baseline VM tests; only explicit no-store fetch policy for existing refresh/logout requests, no session-state behavior change. Record present contracts, gaps, test migration requirements and measurements.
2. Build an isolated prototype with explicit startup state and non-secret marker, storage API error handling, guarded coordination/lifecycle transitions and the client test matrix below. No production deployment. Keep server authorization, cookie settings, factor checks, and endpoint response shape.
3. In a disposable local stack, validate ordinary registered test accounts only. Browser fixture APIs should return fixtures within the test harness; production application must not expose an access-token test/debug bridge. Existing tests that read old localStorage values need normal UI/fixture assertions rather than a new application credential accessor. Update docs/frontend README in same release.
4. Exercise a fresh browser, valid warmed legacy session before/after app update, multi-tab with locks available/unavailable, Safari/iOS, blocked storage/cookies, suspended/resumed page and service-worker update. If mixed app versions or missing cookie support break session continuity, stop the rollout; do not claim no forced logout.
5. Collect metadata only: number of refresh and profile requests per cold/warm bootstrap and two-tab refresh burst, startup latency median/p95, error outcomes, UI transition/key timing, successful reload continuity, no stale-account state and no persisted bearer. No token values or user data in telemetry/test logs. Baseline 401 refresh: one original request, one refresh, one retry; preserve bound. Cold bootstrap adds at most one refresh per page attempt (coalesced), one verified profile load; for N independently bootstrapping tabs, at most N initial refresh calls (no sharing bearers), zero refresh retries for terminal 401; at most one bounded automatic retry for transient server errors, honoring a valid Retry-After or bounded jittered backoff and transitioning to manual retry rather than looping. Confirm actual endpoint capacity and replay anonymized local restore bursts before release; align UI and socket startup to avoid refresh storms. Measure locally; do not infer real hardware/browser p95 from VM tests.
6. Gate on full normal-client/browser/backend regression suite and independent review. Ship atomic compatible frontend/server revision only after approval. Do not promise a rollback through the unmodified old bundle: after legacy removal its bootstrap alone may force login. Prove a rollback build that can resume cookie-only, or document and obtain approval for the normal re-login fallback, without silently re-persisting access credentials. Plan user-visible recovery before switching.

## Required acceptance matrix

| Scenario | Expected invariant |
| --- | --- |
| valid legacy storage + valid same-session cookie, reload | original session resumes; old bearer removed from storage; no login prompt |
| new client login, reload, second tab | memory bearer only; normal cookie refresh; no credential in local/session storage, IndexedDB, Cache Storage, service-worker or BroadcastChannel messages |
| missing/revoked/expired refresh cookie | terminal anonymous state, no protected actions |
| offline, transient HTTP/timeout, malformed response | retryable separate state; no falsely signed-in UI or forced account purge |
| concurrent startup and multiple API 401s | one refresh per page attempt; same-session retry retains original request identity; no automatic mutation under another account |
| login/logout/account switch across tabs; delayed response and ABA | stale work rejected; late cleanup scoped; no newer cookie overwritten/cleared; old drafts/media cannot populate new account |
| logout fails remotely then reload | remain signed out; never revive via lingering cookie; safe retry |
| same-session refresh in two tabs | preserve drafts, chat, user namespace and valid transport |
| old tab + updated tab, app bundle update, BFCache | explicit migration behavior, stale requests canceled, no legacy bearer reintroduced |
| TOTP challenge and password/backup/recovery flows | 202 responses never authorize or persist proof; only verified successful login commits |
| password change/reset, account revoked, session revoke | effective logout/refresh failure, private state cleared once; no late request revival |
| unsupported lock/storage/cookie mode | documented viable behavior, no silent security degradation |
| browser history, downloads/media, private SW cache, notifications | no persisted credentials; authenticated operations resume only after verified identity |

## Verification from this audit

* Existing Node 24 client auth + TOTP suites: 19/19 pass on baseline (normal mocked requests only).
* Existing browser tests contain old storage-specific fixture assertions (security_profile, smoke, sessions_about_polish, active_sessions, totp). They must be migrated and run in a disposable stack.
* No production, real credentials or DB stack accessed. No release readiness claimed.

Independent GLM-5.4 High gate review (account 2, completed, 79.21 s, 6582 tokens including 3683 reasoning): five stop-ship concerns incorporated above: signed-out marker write failure, legacy rollback behavior, suspended lock holder and refresh fan-out, concurrent migration/identity comparison, measured restore-burst capacity/backoff. Review supports staged compatibility work only, not production release.
