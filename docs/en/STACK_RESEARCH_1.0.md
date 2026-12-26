# Stack research after Messenger 1.0 (Vikunja #46)

[Русский](https://github.com/sodanoe/messenger/blob/master/docs/STACK_RESEARCH_1.0.md) ([local](../STACK_RESEARCH_1.0.md)) · **English**

**2026-12-26 · source revision examined: `v1.0.0`, `4bb73bee211fbb0fc6774602538bf4d4a702c5b1`.** The main checkout was not modified. The tests below use only two small synthetic containers on the local QA computer, with network isolation and tmpfs, no production data, and no server configuration changes. This is a research result, not a claim that the product optimizations have already been implemented.

## Decision and priorities

| Order | Independent task | Why | Boundary |
|---|---|---|---|
| 1 | PostgreSQL: measure queries and bloat on reproducible synthetic data; prepare a diagnostic runbook | Low cost, objective optimization evidence | Do not run automatic REPACK or change VPS configuration |
| 2 | React 19.3: prototype calm transitions for **one** panel on mobile | Visible usability improvement at low architectural cost | Separate UX release after the rich-text editor; no API, schema, or global navigation changes |
| 3 | Redis: measure realtime recovery using the existing QA `faults` profile and two API workers, then consider an optional resilient invalidation channel experiment | Potential to reduce recovery latency, not to speed up ordinary sending | Do not replace the source of truth, webhooks, sessions, presence, or existing Pub/Sub without proven benefit |
| Deferred | REPACK in the live environment, a general-purpose event bus, Redis Search/JSON/vector/bitmap, push replacing existing delivery | No evidence of current demand | Revisit only when there is an observed problem and a separate plan |

As of December 26, the official [PostgreSQL versioning policy](https://www.postgresql.org/support/versioning/) and [Redis releases](https://github.com/redis/redis/releases) show PG 19.0 (supported until 2031-11-19) and Redis 8.12.2 (a security release). The [React 19.3 release](https://react.dev/blog/2026/09/09/react-19-3) confirms that ViewTransition is stable. The repository already pins PG 19.0-r1, Redis 8.12.2-r1, React/ReactDOM 19.3.1 (npm lock), and redis-py 8.2.1 (Python lock). This research needs no new dependencies or another major upgrade.

## 1. PostgreSQL 19 — diagnose first, then operate cautiously

The new built-in `REPACK (CONCURRENTLY, ANALYZE)` returns space to the operating system by rewriting tables; query planner, foreign-key checks, autovacuum, and asynchronous I/O improvements also take effect without rewriting the application. See [release notes 19](https://www.postgresql.org/docs/19/release-19.html) and [REPACK](https://www.postgresql.org/docs/19/sql-repack.html).

For Messenger, the interesting areas are:
- `chat_messages`: history, editing/soft deletion, indexes on chat/thread/id; most soft-deleted rows are still live. REPACK will not delete them according to business rules or reduce attached media.
- `message_delivery`: updating a message also updates its position, indexed on (chat_id, version); `app/repositories/chat/delivery_repo.py`, `app/models/delivery.py`. Potential churn.
- `outgoing_deliveries`: bounded worker and terminal-record deletion after seven days (`app/services/outgoing_webhook_worker.py`), readiness index (state,next_attempt_at,id).
- `chat_message_reactions`, `chat_members`: frequent mutations. Do not add indexes by guesswork.
- Search currently processes accessible ciphertext in bounded pages: SQL selects candidates with a membership JOIN, the application decrypts up to 250 candidates with 32 in parallel, and ACL is checked again. `app/repositories/chat/search_repo.py`, `app/services/search_service.py`. PG FTS/GIN/pg_trgm over ciphertext cannot provide ordinary text search; a plaintext index would undermine the chosen storage protection. Do not introduce it.

**Next task:** on a separate synthetic test stand, generate 100k–500k messages, 100–1000 chats, and several activity distributions (many small chats/a single long chat), deletions/edits/reactions/deliveries. Measure cold and warm runs separately, repeating the same seed three times; include history pagination, /changes, chat list, search with ACL, and claim_next. For SQL, use `EXPLAIN (ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON)` only on disposable synthetic data, measuring decryption separately. For HTTP/WS, measure p50/p95/p99, errors, DB CPU/time/block reads, table+index size, WAL, peak disk, lock waits. Low-cost aggregates for a diagnostic command (no message text, user identifiers, or queries in a public report):

```sql
SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd,
       pg_total_relation_size(relid) AS total_bytes,
       pg_relation_size(relid) AS heap_bytes,
       last_autovacuum, last_autoanalyze
FROM pg_stat_user_tables
ORDER BY total_bytes DESC;
```

[PG monitoring statistics](https://www.postgresql.org/docs/19/monitoring-stats.html). `n_dead_tup` is an estimate, not the exact amount of space that can be recovered; do not present percentages as measured bloat. Measure possible savings after ordinary VACUUM/ANALYZE separately. Prefer minimal changes: fix only a demonstrably slow plan; do not change schema/cluster order or tune settings just because of the version upgrade.

Proposed acceptance criterion for an index/query change: improve target-query p95 by at least 20% on two realistic distributions with the same result set; send p95 must not regress by more than 5%; memory/disk/backup time stay within previous operational capacity; ACL/history/pagination remain unchanged. If the benefit does not reproduce, leave the code as it is.

**REPACK only when justified:** plan separate maintenance after demonstrating significant bloat (for example, expected savings of at least 25% with enough absolute space to warrant maintenance), not as a cron job. Official limitations apply: concurrent mode still rewrites heap and indexes, may need a temporary sort, stores concurrent changes on disk, and uses replication slots. There is a final short ACCESS EXCLUSIVE lock, and locks can take time to acquire. Older snapshots may observe an empty table after the swap: it is not fully MVCC-safe. Check long-running transactions, table type/PK, `max_repack_replication_slots`, WAL budget, and resources; do not combine this operation with a migration or backup. A separate operational task should specify a backup/verified recovery, free-space budget of at least the table and index size plus measured WAL/sort/temp and a safety reserve, bounded lock/statement timeouts, an abort procedure, and progress monitoring. Do not promise zero blocking. On a small server with ordinary data volumes, there is no reason to do this now. Important result from the local test: the command worked with `wal_level=replica` and `max_repack_replication_slots=5` on the exact PG19 image; no global wal_level change was necessary.

### Actual lightweight PG19 check (local-only, completed)

```bash
set -eu
n=messenger-repack-proof-$$
proof_password=$(openssl rand -hex 24)
trap 'docker rm -f "$n" >/dev/null 2>&1 || :' EXIT
docker run -d --name "$n" --network none --memory 192m --cpus .3 \
  --pids-limit 96 --tmpfs /var/lib/postgresql:rw,size=96m \
  -e POSTGRES_PASSWORD="$proof_password" -e POSTGRES_DB=stackproof \
  messenger-postgres:19.0-r1 -c shared_buffers=16MB -c max_connections=10 >/dev/null
for i in $(seq 1 25); do
  docker exec "$n" pg_isready -U postgres -d stackproof -q && break
  sleep .4
done
docker exec -i "$n" psql -v ON_ERROR_STOP=1 -X -U postgres -d stackproof <<'SQL'
SELECT version();
SHOW max_repack_replication_slots;
SHOW wal_level;
CREATE TABLE stackproof (id integer PRIMARY KEY, payload text NOT NULL);
INSERT INTO stackproof SELECT i,repeat(md5(i::text),8) FROM generate_series(1,2000) AS i;
DELETE FROM stackproof WHERE id % 4 <> 0;
VACUUM (ANALYZE) stackproof;
SELECT 'before' AS stage, count(*),sum(id),
       md5(string_agg(payload,',' ORDER BY id)) AS checksum,
       pg_total_relation_size('stackproof') FROM stackproof;
REPACK (CONCURRENTLY, ANALYZE) stackproof;
SELECT 'after' AS stage, count(*),sum(id),
       md5(string_agg(payload,',' ORDER BY id)) AS checksum,
       pg_total_relation_size('stackproof') FROM stackproof;
SQL
```

Output: exact PG 19.0, 500 rows, sum=501000, checksum=dac672950fb2c0c39b89054edfdfb34c before and after; 720896 → 335872 bytes (−53.4%). This deliberately bloated heap had 75% of records deleted; the result does not imply similar savings in the real database and was not tested under concurrent load. The demonstration uses a freshly generated temporary password; no real installation credentials are used.

## 2. React 19.3 — transitions, not a global rewrite

[React 19.3 release](https://react.dev/blog/2026/09/09/react-19-3), [<ViewTransition>](https://react.dev/reference/react/ViewTransition), [startTransition](https://react.dev/reference/react/startTransition), [useSyncExternalStore](https://react.dev/reference/react/useSyncExternalStore).

The application uses Zustand; `frontend/src/store/chatSlice.js:setCurrentChat` changes `currentChat` synchronously, clears the previous conversation's state, and increments `chatVersion`. `frontend/src/pages/ChatPage/ChatPage.jsx` renders `Conversation key={version}`; mobile CSS hides either the sidebar or chat-area. ChatWindow binds abort/race guards, unread/read state, editor, list, and threads to the current chatVersion. An external React store cannot reliably be turned into a non-blocking Transition merely by wrapping `startTransition(() => store.setState(...))`: React may repeat the update in blocking mode. `useDeferredValue(currentChat)` risks mismatches between the header, ACL, composer/sending, and history. Do not delay the switch itself, errors, session close/revocation, or protected-content cleanup. Do not change the global store for a cosmetic feature.

**Small prototype:** after #38, select one local state switch, such as the informational right panel (`showContactPanel` / `showGroupInfo` in Conversation). Optionally add a simple 100–160 ms panel enter/exit animation with `default="none"`, without update animations for every WS event. A user's nonurgent click invokes a local React setState within a transition; urgent closure/reset when changing chats remains immediate. Do not wrap the entire workspace or an old message being replaced in a snapshot animation (protected content might visibly linger during cleanup). Avoid duplicate view-transition-name collisions. With unsupported API or `prefers-reduced-motion: reduce`, switch directly without animation. React manages the browser transition itself; do not mix it with manual `document.startViewTransition`. Investigate thread/chat navigation separately if this limited prototype proves useful.

For the browser prototype, measure click-to-correct-panel/readiness/input responsiveness (performance marks on the user action and actual DOM), p95 across at least 30 cycles on desktop and mobile emulation, absence of long blocking tasks and visible jumps, and whether the transition feels understandable. Gate: no p95 regression >10% / >16ms (use the stricter bound), no lost keyboard events, no screenshot/DOM of a prior chat after revoke/logout, enter/exit completes without hanging, reduced-motion and unsupported API have a working fallback, focus after Escape/Back, unchanged scroll/unread/draft; rapid A→B→C, chat reordering under WS, permitted/revoked chat, long history, resize/rotation, mobile keyboard, dark/light. `tests/browser/interface.py`, `threads.py`, `unified_composer.py`, `long_history.py`, four-profile matrix + axe; physical Android/iOS separately (emulation is not a real device).

**Export check completed** in the existing separate 1.0 QA build with lock 19.3.1 (Node26):
```bash
# In a disposable frontend snapshot after a clean install from the npm lock, not the main checkout:
node --input-type=module -e 'import * as R from "react"; console.log(R.version, String(R.ViewTransition), typeof R.startTransition)'
```
Observed `19.3.1 Symbol(react.view_transition) function`. The old local `frontend/node_modules` contained React 19.2.4 without an exported ViewTransition despite lock 19.3.1. Use reproducible isolated `npm ci` following the existing QA rules, not a stale cache. No visual prototype was implemented, and UI tests were not run in this research.

## 3. Redis 8 Streams — an optional durable hint, not another database

[Pub/Sub](https://redis.io/docs/latest/develop/pubsub/), [Streams](https://redis.io/docs/latest/develop/data-types/streams/), [idempotent production](https://redis.io/docs/latest/develop/data-types/streams/idempotency/), [XADD](https://redis.io/docs/latest/commands/xadd/), [AOF persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/). IDMP (since 8.6) prevents duplicate appends with the same (producer, idempotency ID) within the configured map retention. It does not provide exactly-once processing, prove delivery to every browser, or prevent duplicated HTTP calls after a lost response. `IDMPAUTO` is risky for two independent but identical events; prefer an explicit unique event ID. The map has bounded duration and maximum size; changing XCFGSET clears it. Default AOF can lose recent records in a crash. Redis 8.12.2 with AOF is already present in Compose; do not globally switch to appendfsync always without separate measurement.

Messenger's current design already has important guarantees:
- `app/ws/pubsub.py`: broadcast to all API workers via `ws:events:v2`; offline queue stores IDs only, at most 50, TTL 300s. On publish failure, bounded resync hint and reconciliation. `drain_inbox` checks current membership and deletion again.
- `app/services/message_service.py` + `DeliveryRepo`: PostgreSQL cursor and client_id for transactional idempotent sending, including changes/tombstones. `frontend/src/realtime/sync.js` + `useWebSocket.js`: reconnect/periodic reconciliation/refresh, so transient Pub/Sub loss does not mean losing a message from history.
- `app/services/outgoing_webhook_service.py` already transactionally records IDs in PostgreSQL `outgoing_deliveries`; the worker uses `SKIP LOCKED`, validates current target/ACL, max three attempts, max age 1h, and cleanup after seven days. The external endpoint should deduplicate by delivery_id. A Redis Stream over this outbox does not create new product value on its own.
- Presence, rate limits, auth/session revocation, online contacts are separate; do not replace them. Redis AOF/RDB/new streams are part of the operational surface. Do not put decrypted content, names/PII, webhook URLs, keys, access tokens, or plainly private lists into a persistent stream; even limited identifiers are sensitive metadata, so restrict access/retention. Do not add Redis Search/vector/JSON for ciphertext or modules without demand.

**Measure first:** reproduce the following in existing local-only QA (`tests/local/test_faults.py`, two Uvicorn processes, Toxiproxy, `test_resubscribe.py`, `tests/client/realtime.test.mjs`):
1. API crash between SQL commit and Pub/Sub; Redis network drops and recovers while the client remains connected; delivery/recovery of visible events in both workers. Record time from commit to correct UI and recovery p95; test the browser reconnect case separately.
2. Loss response/duplicated/out-of-order notification, redis restart, trim gap, session/membership revoked before replay, deletion/editing after send, multiple tabs, threads/mentions, and 100 VU using the existing highload profile in a separate run. Record baseline full SQL reconciliation.
3. Only if realtime loss is noticeable and supplemental delivery is genuinely needed, prototype opt-in `ws:invalidate:v1` (IDs/version only, separate namespace; no direct client API). Start with small PG outbox invalidation records in the same transaction that commits the change; stable event UUID/ID, SQL as source of truth. Use `XADD IDMP` with a stable logical producer namespace and event ID; do not derive producer ID from process PID. An event can be appended again after window expiry or backup restore, so handlers must be idempotent and use verified versions. Preserve the existing Pub/Sub happy path; the stream only supplements recovery. For broadcast, each API worker reads using its own cursor (a single shared consumer group dispatches to one worker; only dedicated background jobs suit a common group). If a cursor falls outside retention, resync through validated HTTP/DB rather than guessing gaps. Coalesce hints, recheck current session+membership, do not duplicate user notifications after replay (legacy sync remains the source). Do not use global replay to carry plaintext.
4. Prototype limits: a hard entry cap (start with up to 10k) and maximum age (e.g. 300s), trimming by time and length, bounded batches/cursors, and measured AOF rewrite and memory; choose IDMP maxsize/duration based on measured recovery/mark delay/rate, e.g. duration 300 and maxsize 1000 only if rate × max mark-delay < cap. Hitting a cap must fall back to complete reconciliation, not hide gaps. On restart or Redis outage, the application continues normal reconciliation and fails closed if dependencies are unavailable.

Gate: previous mandatory ACL/idempotency suite and API contracts; zero lost **committed** messages/edits/reactions/read-state changes, zero unauthorized data/notifications/double effects after replay; successful existing recovery if stream entries are missing. Measurable improvement: visible-recovery p95 at least twice as fast as baseline or p95 ≤3s after transport recovery at the same load; send p95 regression no more than 5%, WS happy-path p95 regression no more than 10%, no errors, bounded RAM/AOF (e.g. incremental RAM ≤8 MiB and stream metadata budget ≤32 MiB on the same synthetic 100 VU profile; these are project targets, not current measurements), no new unsafe locks. If baseline already meets the target latency, do not introduce a new outbox/consumer. Separate code review for schema, migration/backup/restore, ACL, load, and fault profile; do not replace the delivery source.

### Actual lightweight Redis 8.12.2 check (local-only, completed)

```bash
docker run --rm --network none --memory 96m --cpus .3 --pids-limit 64 \
  --tmpfs /data:rw,size=32m --entrypoint /bin/sh messenger-redis:8.12.2-r1 -ec '
start() {
  redis-server --bind 127.0.0.1 --port 6399 --dir /data --appendonly yes \
    --appendfsync always --daemonize yes --save "" --logfile /data/redis.log
  for n in 1 2 3; do r ping >/dev/null 2>&1 && break; sleep 1; done
}
r() { redis-cli -p 6399 --raw "$@"; }
start
r INFO SERVER | grep ^redis_version
a=$(r XADD proof:stream IDMP outbox synthetic-1 "*" version 101)
b=$(r XADD proof:stream IDMP outbox synthetic-1 "*" version 101)
[ "$a" = "$b" ]; [ "$(r XLEN proof:stream)" = 1 ]
r XADD proof:stream IDMP another-producer synthetic-1 "*" version 101 >/dev/null
[ "$(r XLEN proof:stream)" = 2 ]
r XGROUP CREATE proof:stream testworkers 0 >/dev/null
r XREADGROUP GROUP testworkers worker-a COUNT 1 STREAMS proof:stream ">"
r XREADGROUP GROUP testworkers worker-b COUNT 1 STREAMS proof:stream ">"
r XPENDING proof:stream testworkers
r shutdown save >/dev/null
start
c=$(r XADD proof:stream IDMP outbox synthetic-1 "*" version 101)
[ "$a" = "$c" ]; [ "$(r XLEN proof:stream)" = 2 ]
r shutdown nosave >/dev/null
'
```

Result: exact version 8.12.2; identical producer+iid returned the same stream ID and length 1; a separate producer added a second record; two consumer group workers received one record each with pending=2 (not broadcast). After a **clean** AOF restart, the same ID and length 2 were observed. Verified redis-py 8.2.1 API: `Redis.asyncio.xadd(..., idmp: tuple[str, bytes] | None = None)` and availability of `xcfgset` (inspect.signature, exact QA venv); no additional third-party library is needed. The test is not a power-loss proof and does not test retention expiry; the test's `appendfsync always` and tmpfs are not proposed production settings.

## Research limitations and next tasks

Live workload/production DB size, physical phones, actual production outages, concurrent queries during REPACK, application Stream implementation, and end-to-end browser ViewTransition were not tested. These are separate tasks, only after establishing a baseline and in the existing disposable QA. Profiles: `tests.local.runner faults`, `load --load-max 100`, `browser-matrix` (see `tests/local/README.md`), one heavy profile at a time. Do not start a second concurrent heavy QA stack or change the live server for research. Both synthetic containers above were stopped and removed; installation data and source files were not touched.
