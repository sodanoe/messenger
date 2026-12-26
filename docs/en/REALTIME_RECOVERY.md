# Redis realtime: measuring recovery after faults

[Русский](https://github.com/sodanoe/messenger/blob/master/docs/REALTIME_RECOVERY.md) ([local](../REALTIME_RECOVERY.md)) · **English**

Development task after Messenger 1.0, #50; see the [stack research](STACK_RESEARCH_1.0.md). Measure existing delivery/reconciliation, including ACL, **before** building a new Redis Streams transport. Do not add a Stream, new outbox, retention changes, production Redis tuning, or app/frontend changes as part of this baseline.

## 1. The only permitted environment

The `realtime-baseline` profile uses the [existing local QA runner](../../tests/local/README.md): a new temporary source tree without the installation's .env, fresh PostgreSQL/Redis containers, random credentials, and two real Uvicorn workers on distinct loopback ports. It checks the guard (marker, ports, temporary directory, two container IDs, runner flag), PG major 19, and a fresh DB with only the bootstrap admin before registering synthetic users. There is no live VPS/DB/Redis connection mode. External webhooks are disabled.

The profile additionally launches Toxiproxy and separate Redis routes for workers 1 and 2 to **one** newly created Redis. Before operation, it verifies the exact controller and receiver-proxy topology. Only this invocation's named `redis_receiver` and `receiver_api` can be interrupted temporarily; writer 1 stays operational. On any failure, the disabled proxy is restored in a finally block; the runner closes only the processes/containers it created. Chromium opens the local Vite production build, HTTP/WS proxy to worker 2, and ordinary external browser requests are blocked. Direct sender API calls and a second WS witness use worker 1 with valid synthetic accounts. No direct Redis PUBLISH, forged API responses, patched application code, or reading anyone else's data.

Run **on the local QA computer**, never on the VPS and never alongside full/faults/load/browser-matrix; 100 VU and operator outages are not part of this test. Prepare pinned Toxiproxy/Playwright Chromium and the environment according to local QA if needed.

```bash
PYTHON=.venv-local-qa/bin/python bash tests/local/realtime_baseline_smoke.sh
.venv-local-qa/bin/python -m tests.local.runner realtime-baseline \
  --seed 50 --rt-rounds 3 --rt-healthy-samples 10
```

`--rt-rounds 1|3|5` (that many receiver Redis gaps and browser reconnects), `--rt-healthy-samples 3|10|15`, seed 0…2⁶⁴-1. These commands do not run the general 100VU highload. One browser build per run. Do not change application system timers to speed up the test.

## 2. Scenarios and proof boundaries

- **Healthy:** real send HTTP ACK on worker 1, real DOM of one message on worker 2, real WS frame on the same user's second device on worker 1; observed ID uniqueness in history/DOM and bounded check for a duplicated event. Check four outsider 403 denials (history, changes, thread, scoped search).
- **Redis receiver gap:** receiver remains connected to the browser with its Redis route disabled; `PUBSUB NUMSUB ws:events:v2` falls from two subscribers to one. Owner writes/edits/reacts/deletes/replies in a thread with a personal mention through healthy worker 1; witness sees each corresponding real frame while the browser misses the new message. Enable the same proxy without manual refresh or fabricated event, subscribers return to two; natural reconciliation must restore one new row, current edit/reaction, deletion, thread reply and mention highlight. The thread reply must stay out of the main timeline; history/changes (including tombstone) and mention inbox via real API confirm state. Verify outsider denial and absence of duplicate rows.
- **Browser reconnect:** same scenario with receiver_api (browser TCP/WS/HTTP) disabled, Redis available to both workers. Wait for actual close, then measure real reconnect/sync after writing and restoring without forcing an online event. The second device keeps presence online, so do not rely on the offline queue.
- **Out-of-order:** separately, a real Chromium WS route holds only the actual edit-frame for one target synthetic message and releases it after the actual reaction-frame, duplicates one real creation frame, and replays the saved creation after the real delete. Does not fabricate a payload, version, or ACL. This is intentional client-side reorder/dedup testing, not an observation of natural Redis ordering. Check live DOM and durable API history: edit not lost to a newer reaction, duplicate creation not doubled, stale creation not resurrecting a tombstone.
- **Membership revoked during gap:** actor removes a synthetic member from a group while receiver Redis is disconnected; healthy worker gets member_removed, then actor sends another synthetic message. The removed member must not receive the new frame/DOM, and after restoration their previously displayed local history/sidebar must clear via natural reconciliation. A cached old display during transport unavailability is not the same as a new disclosure; clear time is measured from restore. Check 403 through both workers and outsider. Negative frame observation is bounded in time, not an eternal proof against all disclosures.
- **Session revoked during gap:** a separate synthetic login (victim) uses raw WS at worker 2; another valid session of the same synthetic user revokes that particular session via worker 1 while the receiver subscriber is disconnected. Verify 401 for HTTP/WS-ticket already through the healthy worker. Restore transport and wait for two subscribers, then make an actual new write; the revoked **passive** raw socket must not receive a post-revoke frame. Verify API 401 through receiver; a separate explicit heartbeat then checks socket closure. Do not mistake a test-triggered heartbeat for natural heartbeat latency. This regression is intended to reveal a missed control event, not to assert an issue in advance; if it confirms incorrect behavior, record minimal synthetic evidence separately and open a focused fail-closed fix. Do not mask failures with a weakened negative assertion or fix product code within this harness.

Each scenario has bounded timeouts. Synthetic accounts/groups are separate to avoid mixing caches and rate limits. Rounds have fixed light traffic, seed controls client IDs; random credentials, timestamps and scheduling need not be byte-for-byte identical. UI/ACL/delivery error is a correctness failure and nonzero exit even if other scenarios pass. Failure report contains only a label/error type, no raw exception, token or frame. Performance threshold is separately described in the report and does not replace correctness. No retries conceal failure.

## 3. Metrics and decision criterion

`realtime-baseline.json` in a separate `.qa-results/run-*` contains seed, number of samples, PG version, per-scenario status, check counts, simple evidence, milliseconds and nearest-rank p50/p95/min/max. Healthy case measures request-start→observed DOM and successful HTTP ACK→observed DOM. Exact SQL commit timestamp is not observed: commit was between request start and HTTP ACK, and DOM detection adds minor polling/control overhead. During a gap, ACK→visible includes deliberate outage; the meaningful comparison is confirmed enable of **the same proxy** to observed new message and full UI reconciliation. For revoke measure restore→cache clear; for intentional reordering, separate latency of subsequent convergence after reaction ACK. Do not compare these different quantities.

**Research target:** recovery p95 to fully correct UI ≤3000 ms after transport restore, at the same load. This is a provisional baseline threshold, not a production SLA. 1/3/5 fault rounds are a small sample without statistical guarantees; repeat independent runs on the same computer/seed as needed and do not present a small-sample max as a stable p95. If p95 meets the target and ACL/loss/dup checks pass, a Stream is unnecessary. If not, distinguish existing Redis reconnect/backoff, browser reconnect and reconciliation plan, API latency, rendering, or real loss of live events. First target the existing mechanism/security and repeat **the same** test; a durable invalidation pilot is justified only by measurable incremental benefits after establishing need. A new transport does not itself fix missed revoke or replace session validation.

The report whitelists fixed labels/numbers/boolean checks; no usernames, chat/message IDs, URL, DSN, tokens, raw HTTP/body/frame, content, DOM dumps or browser screenshots. Ordinary runner logs may contain generated test credentials and WS ticket paths; do not publish them. Only a separately checked redacted report is suitable for external communications/files. Do not use this test as an automated production smoke.

## 4. First local smoke (2026-12-27)

Base `afaf4cf`, synthetic fixture, PostgreSQL version_num `190000`, two workers, seed 50, 1 round / 3 healthy, Chromium on the local QA computer. Stack and frontend build passed; all created containers and volumes were removed after the run. Five scenarios PASS, one RED, overall exit 1.

| Check | Observation | Result |
|---|---:|---|
| Healthy, ACK→DOM | p50 7.101 ms; p95 8.226 ms (n=3) | PASS, 3 cross-worker deliveries, 4 ACL denials |
| Redis receiver gap, restore→converged | 4912.684 ms (n=1) | PASS correctness, 3000 ms target not met |
| Browser reconnect, restore→converged | 852.740 ms (n=1) | PASS correctness, target met |
| Intentional reorder, ACK→converged | 27.085 ms (n=1) | PASS dedup, ordering, tombstone |
| Membership revoke, restore→clear | 4300.750 ms (n=1) | PASS, 12 ACL denials, no new messages observed |
| Session revoke, negative regression | New-frame absence assertion failed; HTTP/ticket denials 3/3 | RED, separate security fix required |

These are not production results, not a full load study, and not a stable p95 estimate. Prioritize a fail-closed session-revocation regression and repeat the same baseline after the fix; then run 3/5 fault rounds and analyze Redis backoff/sync. Do not deploy Streams yet. Do not publish raw logs or assert applicability to real installations without verification.

### Repeat following the focused security fix (2026-12-27)

The same smoke with the egress check gave 6/6 PASS, including the session-revoke negative: no new frame, HTTP/ticket denials 3/3. Next, the same local synthetic fixture seed 50, 3 rounds / 10 healthy, extended check 7/7 PASS:

| Check | Observation |
|---|---:|
| Healthy, ACK→DOM | p50 10.066 ms; p95 12.903 ms (n=10) |
| Redis receiver gap, restore→converged | p50 4911.775 ms; p95 4920.766 ms (n=3) |
| Browser reconnect, restore→converged | p50 846.215 ms; p95 851.449 ms (n=3) |
| Full Redis unavailability for receiver worker | natural closure of established WS; no new frame/DOM during outage; restore→converged 1361.673 ms (n=1), all 5 mutations restored |
| Session revoke, negative regression | PASS: no new frame, socket closed before test ping (code 1000), HTTP/ticket denials 3/3 |

The focused current-session check before WS egress needs no new transport. One additional Redis MGET (two keys) per socket/event; up to 32 simultaneous egress checks/worker, total 3 s timeout, no positive cache or manager lock over network wait. Unavailable authoritative Redis fails closed; committed state restores via sync. Sending an already-authorized in-flight message is not an atomic transaction with session revocation. No production/100 VU claims.

Separate targeted auth/WS/faults suite 26/26, including 12 real recipients across two workers and 5 commits: 60/60 frames, request→WS p95 41.683 ms, ACK→WS p95 15.414 ms (clamped to 0 if delivered before ACK). Small pre/post healthy samples do not establish statistical overhead; separate load experiment if needed. Redis recovery is consistently around 4.9 s (3 s target not met), so investigate existing reconnect/backoff separately, not Streams implementation on this sample alone.

### Short Redis gap A/B (#55, 2026-12-27)

Comparison on the same local QA computer: base `ec186be` (diagnostic instrumentation only) and candidate changing one Pub/Sub listener backoff. Three independent pairs of fresh disposable stacks, sequentially: seed 55 base→candidate, seed 56 candidate→base, seed 57 base→candidate. Each run 3 fault rounds / 10 healthy, total 9 short gaps / 30 healthy per arm. All six runs 7/7 PASS (42 scenarios), including ACL/session revoke, committed sync/delete/thread/mention, absence of loss/duplicate, recovery after prolonged Redis unavailability. An independent observer polls NUMSUB roughly every 50 ms through the healthy Redis route; it observes recovery of subscriber count, not the exact resync-hint time.

| Observation | Base | Candidate |
|---|---:|---:|
| Short Redis gap, restore→fully converged p50 / p95 (n=9) | 4913.096 / 4921.690 ms | 936.765 / 1049.977 ms |
| Restore→NUMSUB=2 p95 (n=9) | 4566.485 ms | 762.628 ms |
| NUMSUB=2→fully converged p95 (n=9) | 455.852 ms | 395.304 ms |
| Healthy, ACK→DOM per-run p95 (3×10) | 12.630, 11.911, 12.459 ms | 11.903, 11.988, 13.274 ms |
| Browser reconnect, restore→converged p95 (n=9) | 855.049 ms | 846.989 ms |
| Prolonged Redis unavailability, restore→converged p95 (n=3) | 1359.301 ms | 1363.825 ms |
| Membership revoke, restore→clear p95 (n=3) | 4303.147 ms | 181.100 ms |

The short pause is predominantly resubscription time, not frontend reconciliation. Per-run short-gap p95 for seeds 55/56/57: base 4913.096/4921.690/4914.798 ms, candidate 1049.977/948.156/943.334 ms. Candidate replaces the fixed 5 s wait after Pub/Sub failure with base delays of 1, 2, 4, 5 s, random addition up to 0.25 s with a hard maximum of 5 s; reset only on actual `SUBSCRIBE` acknowledgment. The 1 s minimum bounds retry, prolonged outage does not increase steady-state retry rate. Redis client 8.2.1 `aclose()` disconnects and releases the connection to the pool; an unnecessary `UNSUBSCRIBE` on a failed transport could initiate reconnection and skip cleanup on error. Across all three complete fault suites receiver-worker transport warnings 27→33, candidate base 1 s ×18, 2 s ×3, 4 s ×3, 5 s ×9; healthy worker 0→0, listener crashes 0→0. These are observed failure/retry counts, not a CPU benchmark. Unit 132 passed +111 subtests; tested backoff sequence/cap, reset on ACK, cancellation/cleanup, egress security.

The ≤3 s target was met in all nine short gaps (about 4.69× faster observed p95), but n=9 nearest-rank p95 is the sample maximum, not a production SLA. Healthy uses per-run p95: the original report stores aggregates, not 30 raw latencies, so pooled p95 is not inferred from three p95s. During prolonged outage NUMSUB can recover after browser HTTP reconciliation (seed 55: candidate 3603.145 ms after restore, DOM 1355.645 ms), so clamp the remainder to 0 and do not interpret this as the exact resync time. At the 5 s cap, an arbitrary recovery instant can still wait up to 5 s. Streams, WebSocket auth, membership routing and frontend sync unchanged; no production load/data measured.

## 5. What is not measured

Existing `faults` (`tests/local/test_faults.py`) tests fail-closed full Redis/PostgreSQL outage and lost HTTP response, `tests/unit/test_resubscribe.py` tests reconnect hint, and `tests/client/realtime.test.mjs` tests out-of-order state logic. This baseline does not replace those tests or full browser/regression gates. It does not model API kill between SQL commit/publish, power loss/AOF loss, Redis cluster, 100 VU, long offline retention, physical phones, or real data. Do not claim exactly-once transport: duplicate delivery is permitted, loss of committed current state/duplicate UI effect/access after revocation is not.

Official references: [Redis Pub/Sub delivery semantics](https://redis.io/docs/latest/develop/pubsub/), [Redis Streams idempotency](https://redis.io/docs/latest/develop/data-types/streams/idempotency/), [Playwright WebSocketRoute](https://playwright.dev/python/docs/api/class-websocketroute). Detailed reasons for deferring wholesale migration: [stack research](STACK_RESEARCH_1.0.md).
