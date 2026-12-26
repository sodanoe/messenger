# PostgreSQL 19: safe diagnostics and a reproducible baseline

[Русский](https://github.com/sodanoe/messenger/blob/master/docs/POSTGRES_DIAGNOSTICS.md) ([local](../POSTGRES_DIAGNOSTICS.md)) · **English**

Development task after Messenger 1.0, #48. See the [stack research](STACK_RESEARCH_1.0.md). This runbook **does not start database maintenance** or change schema/indexes, migrations, autovacuum, wal_level, or live server configuration. Diagnostics on live data require an operator-authorized read-only session with time limits; load and `EXPLAIN ANALYZE` checks are exclusively for disposable synthetic data.

## 1. Small reproducible test on the local QA computer

Uses the existing `tests.local.runner`: source snapshot without local .env, fresh PostgreSQL 19.0/Redis 8.12.2 containers, two API services, random credentials, distinct loopback-only ports, temporary QA directory and marker. The profile checks the guard first, refuses to run without the runner flag/container ID, and verifies PG major 19 and exactly the bootstrap admin in a fresh DB with no chats or deliveries **before creating synthetic accounts**. The main checkout is not modified, and no existing installation volumes are used. There is no option to provide a DSN or another server; do not construct the marker manually. External webhooks are disabled. The runner removes only containers, API services and temporary workspace that it created. Run one heavy profile at a time, never on the VPS.

Prepare Python/Node/Docker according to [local QA](../../tests/local/README.md). Minimal harness check (not a load test):

```bash
PYTHON=.venv-local-qa/bin/python bash tests/local/postgres_baseline_smoke.sh
```

Control baseline for two separate distributions:

```bash
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 10000 --pg-chats 100 --pg-samples 10 --pg-distribution balanced
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 10000 --pg-chats 100 --pg-samples 10 --pg-distribution skewed
```

100k / 500k sizes and up to 1000 chats require a separate agreed local run with disk/memory monitoring, not concurrently with full/faults/load:

```bash
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 100000 --pg-chats 250 --pg-samples 15 --pg-distribution skewed
```

Options `--pg-messages 1000|10000|100000|500000`, `--pg-chats 20|100|250|500|1000`, a minimum of 10 messages per chat; `--pg-distribution balanced|skewed`, `--pg-samples 3|5|10|15`. Seed 0…2⁶⁴-1. 500k is not a promise of sustainable production load. Compare the same version, seed, size, distribution, resources and idle computer; do not mix profiles.

## 2. What the profile does

- Creates three ordinary users through the real API v1 (admin login, invite, register, profile); supplementary synthetic users and bot, groups with varying memberships, an outsider's separate private group. Populates only the new DB with fast binary COPY rather than calling the API send route for every seeded row. Valid AES-GCM ciphertext is generated with the current app function using real random nonces and a temporary key. Workload structure is reproducible; cryptographic bytes and UTC churn/claim timestamps necessarily differ. Chat interleaving, varying message lengths, thread anchors/replies, soft-deleted rows, delivery versions and reactions. In the skewed distribution, half of the messages remaining after minimum allocation are in a single hot chat and the others in smaller groups. The seeded fixture includes groups only, no files, direct contacts, bulk membership operations or actual incoming webhooks; the result does not replace full QA.
- Creates a bounded synthetic outgoing-delivery queue (up to 2000 rows, pending/terminal), with a known ready record. The worker does not send anything to an HTTP target. To measure the readiness SELECT from `claim_next`, only the local SQLAlchemy session is substituted with a recorder: fake scalar(None) causes the method to return without UPDATE/commit. Uses the **actual** query builder rather than duplicating SQL manually.
- Records separate before_churn/after_churn measurements. Churn modifies roughly 20% of messages in the first 90% of history (fixed ID remainder, excluding thread roots/replies), soft-deletes approximately half of that subset, updates delivery versions, deletes some synthetic reactions and adds others. ANALYZE after seeding/churn occurs only on the disposable DB. These changes model churn, not real concurrent sends.
- Plans: actual SELECTs from ChatRepo chat list, MessageRepo latest/older/hot/ordinary/denied history, thread history/list, DeliveryRepo page, SearchRepo global/scoped candidates, and worker readiness SELECT. Each SQLAlchemy Core query is measured separately from HTTP: first pass + warm repeats, row count, nearest-rank p50/p95/min/max. All EXPLAINs use ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON, TIMING OFF **only** on the disposable database. Ordinary probe transactions are read-only, bounded by statement/lock timeouts, then rolled back; only the worker's locking SELECT runs in an explicitly marked read-write transaction that rolls back without a write. EXPLAIN runs after the first measurement of the same bound SQL without serializing bindings.
- HTTP: real versioned API via loopback, chat list, latest/older timeline, thread history, changes, and global encrypted search. No mark_read. Checks exact synthetic membership, valid IDs, decrypted marker, pagination/order, thread anchor and change-tombstone membership. Each phase checks eight 403 denials for access to another user's chat/history/changes/thread/search (both users) and confirms that the outsider's global search sees only their own group; SQL history_denied returns zero rows. Do not weaken the checks after a timeout/error; fix or document the cause.
- First-pass measurement is not a cold-cache run: seeding/ANALYZE already warm tables; warm repeats are descriptive, not a production SLA. Do not flush global OS cache on the user's computer. HTTP includes SQL, ACL, decryption, rendering/JSON; SQL Core separately includes row fetch but not the complete ORM/render path. Compare each variant at least three times under the same local conditions.

Artifact `.qa-results/run-*/postgres-baseline.json`: seed/size/distribution/PG version, phases, churn counts, p50/p95, table/index counters, cumulative DB read/hit/temp/WAL/deadlock and wait-event categories before/after; whitelisted numbers and plan structure (Node Type/Relation/Index/Join/Strategy), no SQL text, filters/output/settings, bind variables, DSN, tokens, real names, message content or user/chat IDs. `run.json` records the revision. Harness errors print a fixed type/label without raw SQL/HTTP exceptions. Ordinary local runner API/log artifacts contain only synthetic activity; before publishing a report, check that logs with temporary credentials are not included. Do not transfer the test outbox or fixtures to a live DB.

If small-sample p95 is noisy, increase the number of comparable independent runs instead of drawing a conclusion from a single number. Do not interpret shorter times after churn as proof of improvement: the live-row proportion, statistics and cache warmth differ. Do not compare first_ms and warm p95 as an optimization effect.

## 3. Read-only diagnostics on a live installation (operator authorization only)

Example of a bounded SQL session using previously granted least-privilege monitoring rights (not the disposable runner; never pass a real DSN or credentials on the command line/in chat):

```sql
BEGIN READ ONLY;
SET LOCAL statement_timeout = '2s';
SET LOCAL lock_timeout = '1s';
SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd,
       pg_total_relation_size(relid) AS total_bytes,
       pg_relation_size(relid) AS heap_bytes,
       pg_indexes_size(relid) AS index_bytes,
       last_autovacuum, last_autoanalyze
FROM pg_stat_user_tables
ORDER BY total_bytes DESC;
SELECT xact_commit, xact_rollback, blks_read, blks_hit,
       temp_files, temp_bytes, deadlocks
FROM pg_stat_database
WHERE datname=current_database();
SELECT coalesce(wait_event_type, 'none') AS category, count(*) AS sessions
FROM pg_stat_activity
WHERE datname=current_database() AND pid<>pg_backend_pid()
GROUP BY 1 ORDER BY 1;
ROLLBACK;
```

Do not expand monitoring privileges to obtain query text, usernames or session-table data; do not scan message contents. Counters are cumulative and estimates can lag; `n_dead_tup` is **not** the number of bytes recoverable. The query may time out or receive permission denied: identify the cause, do not remove its limits. Track size growth and counter deltas over time, correlating them with real symptoms and workloads. Monitor disk free space separately from DB table sizes; rewriting tables does not reclaim media files.

[PG19 cumulative stats](https://www.postgresql.org/docs/19/monitoring-stats.html), [EXPLAIN](https://www.postgresql.org/docs/19/sql-explain.html), [REPACK](https://www.postgresql.org/docs/19/sql-repack.html).

## 4. Optimization decision and maintenance

1. If there is no reproducible bottleneck, **change nothing**. An index/query decision is a separate changeset after baseline only; target-query p95 improvement ≥20% on two distributions, send p95 regression no more than 5%, unchanged ACL/history/cursor/media and acceptable storage/backup. Check SQL baseline + HTTP, standard unit/client/browser, migration/backup/restore if the schema changes. Send p95 requires the existing API/WS `load` profile; this read baseline does not measure it.
2. If sizes are increasing, first investigate ordinary autovacuum/ANALYZE and the actual proportion of soft-deleted (logically live) rows. Do not automate `REPACK`, `VACUUM FULL`, `CLUSTER`, fillfactor/tuning changes or global settings. Rewriting data will not delete the business archive or reduce media.
3. REPACK only as a separate, approved operation after measuring significant absolute and relative benefit: document a fresh verified backup/restore, available disk ≥ table+indexes + measured WAL/sort/temp + reserve, slots/memory, absence of long-lived snapshots/DDL/backup, time/lock limits, progress monitoring and abort/integrity-check plan. Even the concurrent variant acquires ACCESS EXCLUSIVE at the end; in PG19 it is not MVCC-safe for preexisting snapshots. Separately test concurrent writes, old snapshot, lock waits, abort, checksums and peak disk **only** on disposable data. Do not run it on the VPS from this runbook or promise zero blocking.
4. A redacted aggregate report plus reproducible command is sufficient to inform the next decision; do not publish real query binds, plaintext, EXPLAIN filters or secrets. Until benefit is measured, production code/schema remain unchanged.

## 5. First actual harness baseline (2026-12-26)

Candidate #48 based on source revision `5f13d3386522c3967a0e84a6e81fdaa25acb20c5`; PG version_num=190000, seed=48. **Three sequential disposable runs completed successfully (exit 0)** with all created containers removed. Both phases passed in every run: 11 SQL probes with actual EXPLAIN JSON, 6 versioned HTTP endpoints, 8 ACL denials and global outsider search in each phase. Total: 66 plans, 36 endpoint measurement sets, and 48 verified 403 denials. All three redacted JSON reports were checked: no raw SQL/expression fields, URL/DSN, tokens, synthetic usernames, or marker text.

| Synthetic workload | Messages per chat | Warm samples | Churn: changed messages | SQL chat-list p95 before → after, ms | HTTP p95 range across both phases, ms |
|---|---:|---:|---:|---:|---:|
| Smoke 1000/20 balanced | 50 | 3 | 149 | 1.607 → 4.640 | 50.862–75.097 |
| 10000/100 balanced | 100 | 10 | 1540 | 7.623 → 16.597 | 58.888–156.689 |
| 10000/100 skewed | 55–4510 | 10 | 1527 | 11.313 → 20.183 | 61.506–162.759 |

Observations, not claims about a bottleneck in the live installation:

- The 10k fixture chat-list plan includes a full scan of synthetic `chat_messages` and correlated latest-message subqueries. It is worth comparing on 100k–500k with realistic alternative index/plan arrangements, but not changing anything by guesswork. At 10k, ordinary authorized history/changes SQL p95 was up to about 12ms in these runs; HTTP p95 varied noticeably (auth/render/decrypt/network/runtime).
- The defensive history-denied SQL query (direct repository call, **not an HTTP API denial**) on the skewed fixture returned exactly zero rows, but warm p50=400.288/332.507ms and p95=411.710/344.756ms before/after churn. First-pass EXPLAIN showed the membership JOIN last: 3635/3314 hot-timeline rows processed, 7743/11070 shared hits (balanced denied: 2 hits, p95 1.810/5.458ms). EXPLAIN Execution Time of 11.051/18.280ms was substantially lower than warm fetch timings: prepared-plan, repetition or runtime differences could explain it; the cause was not verified. EXPLAIN runs after the first measurement and may not match the plan after repeated prepared-statement executions. The actual API checks membership first, and all 403 checks passed; API denial latency was not measured. ACL was not bypassed. This warrants separate guard/predicate and query-planning investigation, not a claim of an exploitable vulnerability or weakening authorization checks.
- Balanced synthetic churn increased total_bytes of `chat_messages` from 3923968 to 4685824 and of `message_delivery` from 1589248 to 1941504, with approximately 1540 additional estimated dead tuples. This is an expected effect of controlled UPDATEs, not an estimate of reclaimable space or grounds to run REPACK.

These are one successful run of each distribution, not three identical profile repetitions, and not measurements of cold cache, physical disks, high concurrency, 100k/500k or production workload. Do not promise percentage improvements from this data. Conclusion: #48 provides a usable local measurement harness and runbook but **does not change query code, indexes, schema, or server configuration**; first run a reproducible targeted benchmark and open a separate task if the benefit is confirmed.
