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

## 6. Separate query-planning review (#51, verification plan, not a proven bottleneck)

In original #48 seed 48, 10k/100 skewed defensive repository history-denied already took 394.843 ms on first execution before churn and 702.889 ms after, warm p95 411.710/344.756 ms. Separate EXPLAIN ANALYZE reported 11.051/18.280 ms. The plan returned 0 rows, but membership JOIN was last after a large hot timeline scan. The API does **not** make this SQL call when membership absence is already known: `MessageService._require_history_access` uses `MemberRepo.get_single_member` (`uq_chat_member`), then the guarded SELECT, followed by another check before responding. All 403s were verified; this is latency diagnosis, not an ACL bypass or proven DoS.

Possible unverified causes: reusable asyncpg prepared plans and PostgreSQL auto generic/custom selection after repeated executions of one SQL shape, high-cost JIT, runtime/driver overhead, different standalone EXPLAIN plan. #48 ran authorized hot latest and ordinary before denied — same SQL with different bindings; a fresh denied-only connection may not reproduce the old result. For chat-list `ChatRepo.get_user_chats_with_details` uses correlated latest/incoming/timeline-incoming `id DESC LIMIT 1`; the old plan at 10k scanned all `chat_messages`, hash joined and did repeated backward PK probes. `(chat_id,thread_root_id,id)` helps timeline but does not fully cover chat-wide latest; benefit of a separate index or LATERAL rewrite is unproven.

**Opt-in QA-only mode** (same disposable guard, PostgreSQL 19, synthetic fixture, no real data, one stack at a time):

```bash
# Coordinate local slot. Never VPS or alongside full QA.
for seed in 48 49 50; do
  for distribution in balanced skewed; do
    .venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
      --seed "$seed" --pg-messages 10000 --pg-chats 100 --pg-samples 10 \
      --pg-distribution "$distribution" --pg-query-study || exit 1
  done
done
```

First one smoke pair seed48, then independent repetitions; do not mix before/after churn. Mode order within each query rotates by seed/phase/query to control order effects; alternate fresh candidate/base stacks for later comparisons. `--pg-query-study` is bounded to 1k/10k/100k, ≤250 chats, 10/15 samples; 100k only in a separately authorized slot if 10k establishes the mechanism. No 500k/100VU here. Existing baseline unchanged without the flag.

- In each phase run ordinary baseline first, then exact repository SELECT for chat-list, authorized hot/ordinary, denied hot/ordinary, membership guard and denied after `samples+1` hot + `samples+1` ordinary authorized priming on the **same** physical prepared statement. Each `auto`, `force_custom_plan`, `force_generic_plan` gets one new physical PostgreSQL connection from NullPool, same URL/dialect; `SET LOCAL plan_cache_mode` only in a read-only rollback transaction, 15 s timeout, 2 s lock timeout. Never apply forced mode globally or to production.
- Each iteration stores only SQLAlchemy execute/fetch timing, driver boundary and difference (not exact server/ORM timing), pg_prepared_statements generic/custom counters and selected plan type; exact query text is used only for local lookup. Check stable prepared name/counter increment and identical result in memory; denied/guard strictly 0 rows, authorized >0 and identical ordered rows across modes. Mixed priming records continuous counters and timings. SQL/bind/name/rows are not serialized. After **all** timed calls run `EXPLAIN ANALYZE EXECUTE` on that same prepared statement (not a new standalone SELECT); deliberately no earlier EXPLAIN to avoid changing auto-plan counters. Its separate counter delta tracks the actual plan, which can differ from the previous call. Name and synthetic argument allowlists admit only driver-generated identifier, bounded ints and fixed `.bin`, rejecting any other value. Do not export raw logs. JIT settings only boolean/numeric thresholds and allowlisted JIT metrics; TIMING OFF may omit JIT breakdown.
- `first` is a new backend/first execution of the prepared statement, **not** cold shared buffers/OS cache: seed/ANALYZE and ordinary baseline warmed data. Do not flush system cache. Actual HTTP API separately measures serial hot/private 403 with the exact current v1 forbidden envelope and no rows/identifiers and 12 mixed auth/list/history/denied requests at concurrency=2; every response checked for ACL, timeline/IDs/content. Bounded requests/s describes only this short synthetic burst, not sustained capacity.

**Stop/go after results:** change nothing in `app`, schema/index or global PostgreSQL config yet. First reproduce on ≥2 of 3 independent skewed runs; if fresh/mixed auto really transitions generic/custom counters and forced custom/generic materially differ directly in driver timing and exact prepared EXPLAIN, investigate cause (plan/buffers/JIT). Never infer causality from a counter or separate EXPLAIN alone. Actual denied HTTP timing is a separate result; if it remains fast, prioritize direct defensive SQL based on real cost, not a claimed HTTP vulnerability.

Then separate **candidates**, each measured independently only if bottleneck is confirmed: (1) uncorrelated membership EXISTS within the same SELECT with `ChatMessage.chat_id=chat_id` and exact `(chat_id,user_id)` pair (or additional one-time guard; keep existing pre/post ACL and `viewer_id=None` semantics); (2) for chat-list investigate `LATERAL LIMIT 1` preserving empty/hidden/favorite, last incoming any thread vs timeline, deleted/media/order; (3) partial `(chat_id,id DESC) WHERE is_deleted IS FALSE` only with a demonstrated benefiting plan at 100k and size/insert/churn/storage checks, do not duplicate timeline index speculatively. No membership/authorization caching or removal of current checks; do not substitute global latest for timeline latest, no speculative production-wide plan setting.

Go for a separate patch: ≥3 matched fixture/seed runs, credible plans+metrics, consistent ≥30% relevant warm p95 benefit (prefer ≥2× for 400ms denied), exact row/order/ACL/history/changes/thread/mentions checks green, no consistent >10% authorized latency/short mixed throughput regression beyond observed variance; an index needs measured write/churn/space consequences. If benefit is not reproducible, metrics noisy or ACL/semantic regression, do not deploy. Repeat 100k only with approval. Initially the hypothesis was open; actual results below.

### Actual result (2026-12-27, no product changes)

Exact base `337e3de`, three independent fresh runs of each 10k/100 distribution: seeds 48/49/50, 10 warm samples per case/mode/phase, i.e. 30 observations per shape/phase. All six runs passed, including both churn phases, exact ordered row equality across modes, all defensive denials 0 rows and HTTP ACL/403. Initial test with mistaken legacy error envelope excluded; corrected assertion requires the exact v1 forbidden envelope with no other fields. All stacks disposable, cleanup confirmed.

| Direct SQL warm p95, mixed authorized→denied (n=30 per mode/phase) | Before churn | After churn |
|---|---:|---:|
| Skewed auto | 415.705 ms | 381.872 ms |
| Skewed forced generic | 432.922 ms | 353.078 ms |
| Skewed forced custom | 15.853 ms | 16.900 ms |
| Balanced auto | 2.310 ms | 3.015 ms |
| Balanced forced generic | 2.224 ms | 2.954 ms |
| Balanced forced custom | 5.610 ms | 5.150 ms |

**Causality confirmed in this synthetic fixture:** in all three skewed auto mixed runs, transition to generic occurred after 12 of 22 custom authorized calls before churn and 15 of 22 after, all subsequent 11 denied executions generic. Fresh denied-only auto remained custom (p95 20.145/19.022 ms). Exact prepared EXPLAIN after mixed auto showed 537.682–578.506 ms before churn, 458.805–469.125 ms after; forced custom 10.631–10.977/10.885–12.597 ms. Generic nested-loop reply outer join materializes a large hot-chat row set and discards 15.51–15.59M combinations before churn, 13.02–13.28M after, while membership is still evaluated last (0 rows). Custom uses PK lookup for reply; JIT disabled in this environment, driver boundary agrees with outer latency. No global force-custom: in balanced, forced custom is even slower than generic.

Actual HTTP denial separately: hot 403 p95 across six runs and both phases 45.067–48.006 ms, exact v1 envelope and no message data; membership guard auto SQL pooled p95 ≤0.259 ms. Confirms ordinary API is protected by the earlier check, **not** a claim that direct repository latency is reachable by a normal external unauthorized request. Bounded mixed burst ~31.7–38.7 requests/s, not a capacity benchmark. Original chat-list SQL p95 7.106–16.155 ms, focused fresh connections auto 15–22 ms; causal benefit from a new index at 10k not shown. Defer index/100k to a separate request/meaningful objective.

Next separate candidate, tested below: uncorrelated same-statement EXISTS on exact bound `chat_id,user_id`, instead of the single optional membership join, with the same `ChatMessage.chat_id=chat_id`; unique membership gives 0/1 equivalence. Expect one-time gate/InitPlan, expensive nodes actual loops=0 when denied. Preserve all service pre/post guards, viewer=None path, filter/order/limit, media/reply/thread/pinned/changes semantics. Check exact ordered row parity of former JOIN and new EXISTS in one synthetic DB/snapshot (do not compare random ciphertext across stacks), then matched 3-seed A/B and targeted API regressions. Do not deploy before demonstrated benefit and green safety.

### One-time membership gate candidate: A/B result (2026-12-27)

Only the optional membership predicate in `MessageRepo.get_history_with_details` changed: uncorrelated same-statement EXISTS on `(chat_id,user_id)` with the same bound `ChatMessage.chat_id`; unique membership preserves former 0/1 semantics. Service pre/post ACL, internal `viewer_id=None`, other projection/join/filter/order/limit, Redis/DB global config, schema/index unchanged.

Six matched fresh synthetic candidate runs (seeds 48/49/50 × skewed/balanced, 10k/100), compared with six base runs, all both churn phases green. Mixed authorized priming→denied SQL warm pooled p95 (30 observations per shape/phase/mode):

| Mode | Before churn, base → candidate | After churn, base → candidate |
|---|---:|---:|
| Skewed auto | 415.705 → 0.293 ms | 381.872 → 0.342 ms |
| Skewed forced generic | 432.922 → 0.329 ms | 353.078 → 0.299 ms |
| Skewed forced custom | 15.853 → 3.481 ms | 16.900 → 2.761 ms |
| Balanced auto | 2.310 → 0.487 ms | 3.015 → 0.306 ms |
| Balanced forced generic | 2.224 → 0.372 ms | 2.954 → 0.307 ms |

All 108 actual prepared denied plans (6 runs × 2 phases × 3 cases × 3 modes) have `chat_messages` expensive scan nodes actual loops=0, join pairs=0, root shared hits≤2; membership index 0 rows. Mixed auto exact prepared EXPLAIN skewed 0.112–0.140 ms rather than 459–579 ms. For authorized hot/ordinary 72/72 matched query plans have identical `chat_messages` node/index/rows/loops and root shared hit count. Focused authorized auto warm p95 skewed hot 21.498→12.364/20.899→11.578 ms, ordinary 13.994→9.637/15.092→10.767 ms; forced generic similar (hot 18.028→17.894/17.254→16.080 ms, ordinary 4.207→4.214/5.295→5.178 ms). This improves the defensive repository path, not a promise of externally visible HTTP acceleration: the service already rejects earlier.

Separate targeted suite 105/105 PASS. On a rich synthetic fixture actual former JOIN (exact legacy membership join on same repository statement with viewer=None) compared to EXISTS in one repeatable-read read-only DB: 63 comparisons, 9 variants (all/latest-limit/timeline/cursor/thread/thread-cursor/IDs including deleted/foreign-ID/empty IDs) × owner/member/outsider/viewer=None before revoke, member/owner/viewer=None after. Exact ordered projection keys + rows matched, denied always 0, attachment/reply attachment/deleted reply target/thread/delivery semantics verified. Actual history/pins/changes/thread/403 and existing message/read/search/mentions/saved/media/direct/group/channel regression suites green.

**Transparent HTTP control:** in the first six separate fresh-stack comparisons observed authorized hot history p95 before skew churn was `[62.814,65.033,64.285]→[68.168,71.357,74.031]` ms; in two additional alternating fresh matched seed48/49 pairs (candidate→base, base→candidate), p95 `63.720→73.939` and `62.117→74.222` ms. Unchanged chat-list after churn in the same pairs `64.354→97.524` and `64.373→80.744` ms. These observations were retained, not discarded; separate stacks perform sharply different quantities of heavy SQL before HTTP, so causality is ambiguous from those measurements. Short mixed burst 12 requests/concurrency=2: original skew before median requests/s 34.488→32.952, after 34.410→33.638; balanced before 34.485→34.696, after35.235→35.809. Not a capacity benchmark.

To isolate effect, separate bounded crossover: two fresh disposable stacks (seed48, same 10k/100 skewed) sequentially, source/worker order swapped; one PG/Redis and shared fixture/token within each. SHA256 of each snapshot confirmed sole product file difference `message_repo.py`, alembic and deploy identical; second orientation swapped worker sources. Real HTTP calls in strict alternating order, 3 warmup +20 measured pairs per endpoint/phase/stack; total 480 timed pairs, all exact parsed response-body equality/ACL including unchanged chat-list control and 403. No product timing hooks, SQL workload before HTTP, or load concurrency. Local disposable only, redacted reports.

| HTTP crossover pooled p95 (n=40 per arm/phase) | Before churn, base → candidate | After churn, base → candidate |
|---|---:|---:|
| Authorized history | 70.035 → 67.853 ms | 71.009 → 68.361 ms |
| Unchanged chat-list | 81.216 → 80.190 ms | 79.371 → 78.755 ms |
| History cursor | 67.628 → 63.200 ms | 68.950 → 63.152 ms |
| Thread history | 81.800 → 77.485 ms | 69.408 → 71.792 ms |
| Changes | 71.235 → 67.306 ms | 64.247 → 63.762 ms |
| Actual denied 403 | 48.108 → 47.296 ms | 47.375 → 47.039 ms |

Strong ~39–41 ms difference between first/second request in a pair independent of arm (including unchanged control), so analyze balanced pooled p95 and same-position medians, not misleading median per-pair relative ratios. Authorized history before first-position median 59.24→56.23 ms, second-position 20.91→16.84 ms; after first 69.39→66.09, second 31.16→27.55 ms. In each of two orientations authorized history p95 did not worsen, all bodies matched. Thus separate-stack HTTP regression did not reproduce in controlled crossover; no attributable authorized regression observed **in this synthetic measurement**. No assertion of specific network cause of position effect without separate test. Small local sample, not production SLA, no claim of user-visible speedup. Candidate clears for subsequent full regression gate; no new indexes / 100k / global plan settings. All temporary DB/Redis/workers/volumes closed.

## 7. Large synthetic capacity baseline (#56, 2026-12-27)

Messenger 1.2.0 exact `54d60ca`, schema47, PostgreSQL 19.0 / Redis 8.12.2, seed48, 100 group chats, skewed, 10 warm samples per phase; two separate disposable runs sequentially. Current seeder is compatible with new auth schema; no synthetic account enrolled in MFA (QA runner permits enrollment), factor telemetry off. SQL history/chat-list unchanged since 1.1.4, but auth and scale/plans differ; comparison to #51 at 10k is descriptive, not causal speedup. Existing isolated QA venv with vetted PyOTP 2.12.5 used, no global installation.

```bash
# Coordinate local slot and resources, one disposable run at a time.
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 100000 --pg-chats 100 --pg-samples 10 \
  --pg-distribution skewed --pg-query-study
# Only after successful smaller run and checking resource headroom:
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 500000 --pg-chats 100 --pg-samples 10 \
  --pg-distribution skewed
```

Actual runs used the same QA stack/guard and a separate bounded wrapper with existing resource sampler. Start 12 CPU, ~21 GiB available RAM and ~162 GiB disk; start guard RAM≥8 GiB, disk≥30 GiB, load1≤6. Stop own processes for RAM<4 GiB, disk<20 GiB, additional swap>2 GiB, load1>10 for three consecutive checks or 12/15 min budget for 100k/500k; host checks roughly every 5 s. No limit reached, all temporary services/containers/volumes cleaned. 500k deliberately **without** forced query-study (guard ≤100k). No real messages/media, VPS or 100 VU, no schema/index/product changes.

| Observation | 100k/100 skewed | 500k/100 skewed |
|---|---:|---:|
| Messages per chat min–max (synthetic) | 510–49,510 | 2,530–249,510 |
| Churn edited/soft-deleted | 15,421 | 76,827 |
| Full baseline elapsed after stack startup | 36.702 s | 60.007 s |
| Whitelist table/index total before→after churn (MB decimal) | 53.55→66.62 | 258.94→326.31 |
| Cumulative WAL bytes at end (MB decimal) | 134.11 | 809.91 |
| Sampled peak PostgreSQL container memory | 131.1 MiB | 211.4 MiB |
| Sampled peak Redis/container / API process RSS / probe RSS | 5.80 / 149.03 / 115.85 MiB | 6.03 / 148.36 / 117.33 MiB |
| Host min available RAM / disk; max load1 | 20.76 / 161.69 GiB; 0.56 | 20.70 / 160.83 GiB; 1.13 |
| Peak sampled PG CPU (% of one core), swap delta | 77.1%, 0 | 97.4%, 0 |

Resource samples 6/9, host samples 7/12, 0 sample errors; values are observed samples, not exact high-water. Whitelist relations are not entire DB size; cumulative WAL covers whole run, not steady-state storage. Both: zero temp files/deadlocks, 8/8 HTTP ACL denials in each phase, outsider global search restricted, defensive SQL denied strictly 0 rows. At 100k also all query-study exact row parity and actual 403/mixed ACL passed. At 500k forced plan/403 timing study not run.

| Warm p95 (10 samples/phase), before→after churn, ms | 100k | 500k |
|---|---:|---:|
| SQL chat-list | 4.428→3.886 | 5.393→4.732 |
| SQL hot timeline latest | 6.928→4.420 | 6.962→4.956 |
| SQL hot timeline cursor | 6.089→6.070 | 6.492→5.081 |
| SQL defensive history denied | 5.258→4.042 | 3.518→4.717 |
| SQL thread history page | 3.915→0.699 | 3.920→0.632 |
| SQL thread-list | 4.418→3.068 | 57.760→58.871 |
| HTTP chat-list | 72.151→55.614 | 57.251→58.003 |
| HTTP history | 67.018→71.947 | 62.044→69.207 |
| HTTP thread history | 102.131→85.170 | 269.044→349.527 |
| HTTP changes | 87.969→81.178 | 173.283→186.073 |

Actual chat-list custom plan at both sizes uses PK probes/latest for accessible chats, no full `chat_messages` scan; no new index justification. At 100k forced generic chat-list after churn p95 145.996 ms and actual full scan of 100k rows; auto remained custom (4.177 ms), generic selection in real API workload not demonstrated; **do not change** global plan settings. Defensive history gate confirmed: ordinary denied EXPLAIN ~0.11–0.12 ms / 2 shared hits / 0 message scan loops; 100k mixed authorized→denied forced generic p95 0.328/0.330 ms, auto custom 4.117/4.407 ms; actual HTTP hot 403 p95 47.926/46.756 ms. 500k ordinary baseline only, do not claim forced generic checked there.

**Separate scale observation, no causal conclusion for HTTP:** at 500k the synthetic fixture has one extremely long hot thread (35,644 replies versus 7,072 at 100k). Actual `thread_list` plan aggregates all replies of one root using existing `ix_messages_chat_thread_id` + Bitmap Heap Scan; ~18k shared read blocks at 500k (PostgreSQL shared-buffer misses, not proof of physical disk I/O). Thread history/changes HTTP tails are longer, while narrow SQL history page/changes page are fast. Side query `thread_counts`, rendering/decryption, plan/cache are possibilities, but causality not measured. If important for real use, separate focused follow-up to measure exact count/render/query timing and realistic many-root fixture, preserving count/ACL/changes semantics. Do not change index/schema/denormalized counters based on this sample.

One run per size, n=10 nearest-rank p95 is sample maximum. Seed/ANALYZE already warm data; true cold cache not measured, shared reads not physical reads. Fixture only synthetic groups without real media, one hot root and near-constant membership counts; this tests behavior at data volume, **not** production capacity, high concurrency, throughput SLA or a promise to withstand 500k messages on arbitrary hardware.

## 8. Duplicate reply counts: focused follow-up (#58, 2026-12-27)

Base `36df4cf7bcd11f989d76a6314d4bb76052d0ae8b`, candidate changes only `MessageService`/`MessageRenderer`, no schema/API/index/global settings. Native synthetic diagnosis (500k/100 skewed seed48, one hot root with 35,644 live replies, 10 warmed requests) localized the duplicate work: in `get_thread` root renderer calls `thread_counts` (median 62.182 ms), then service again (63.242 ms); in `list_threads` initial repository count/max already takes 63.105 ms, rendering recounts 61.476 ms. Separate stage measurements, do not add quantiles. `/changes?after=0` single count 68.083/69.925 ms before/after churn is necessary for current reply counts in sync body; page SQL 0.639/0.534 ms, so this count is **not** removed. Later page without hot root is faster. No cache/new counter/index.

Candidate passes a complete request-local anchor→count map to renderer: `get_thread` reads once after page (root field and top-level count share one snapshot); `list_threads` uses count from existing page, no second `thread_counts`. Absent plain root still omits `thread_reply_count`, existing empty anchor has 0, directory excludes empty branches, deleted/orphan root and missing last reply/pagination/follows unchanged. ACL pre/post, viewer guard and directory membership JOIN preserved. A concurrent write can still change page/count between reads; no whole-page transaction snapshot guarantee. Default renderer for ordinary history and `/changes` unchanged.

Native unprofiled crossover, shared disposable DB, alternating AB/BA: extreme thread p95 184.609→120.744 ms before churn, 178.922→121.718 after; list 173.712→112.220 /175.414→116.436. `/changes` after p95 130.393→135.555 (+3.96%) with pronounced order effect around ±40 ms; do not infer causal regression/acceleration. Many-root control (1000 anchors, measured root 1951 replies) did not show consistent HTTP tail benefit: thread p95 80.536→86.966 /63.771→66.639, list 77.621→78.124 /77.043→73.760. No general acceleration promise.

### Independent warmed block control

Independent repeat on fresh guarded 500k/100 skewed seed48, one disposable PG19/Redis, two real worker snapshots exact A=base and B=candidate, shared fixture/token; SHA256 snapshots confirmed sole two changed product files, schema/deploy identical. Persistent connection per endpoint/arm/phase, ABBA/BAAB block order alternating by phase/endpoint, 4 warmups +16 measured samples/block, n=32 per arm/endpoint/phase. Exact parsed response-body equality on all requests including warmups and 10/10 exact v1 403 per phase. No API profiler or concurrent load during timed series. One preliminary independent fresh run completed all performance series/ACL, but separate concurrency fixture wrongly expected HTTP200 instead of documented 204 for follow; raw series not saved, performance summary retained, incomplete concurrency proof excluded. Corrected repeat exit0.

| HTTP warm p50/p95, ms (n=32 per arm) | Before churn A→B | After churn A→B |
|---|---:|---:|
| Thread | 202.676/209.899→130.688/136.668 | 184.544/203.396→122.014/128.801 |
| Thread list | 198.943/205.065→126.471/131.534 | 174.102/180.001→115.348/117.241 |
| Changes after=0 | 131.609/134.784→134.338/144.418 | 126.020/134.645→126.404/130.879 |
| Changes later | 56.097/62.512→56.113/58.965 | 78.013/83.271→79.949/85.074 |
| Timeline history | 60.162/63.798→61.655/72.003 | 72.418/78.025→72.028/76.711 |

Thread/list p95 around 35–37% lower in extreme synthetic, both measured blocks faster. **Unfavorable control observations retained:** changes before +7.1% tail, after −2.8%; timeline before +12.9% isolated tail, p50 +2.5%, after −1.7% tail. One candidate timeline block p95 78.904, other 65.261; base 67.003/63.798. Earlier independent fresh performance run did not reproduce controls at that magnitude (changes +1.4/−1.5%, history +3.9/−4.4%); thread p95 208.808→137.487/202.740→131.959, list 217.789→131.959/214.359→132.290. Native and independent measurements show no consistent attributable regression on unchanged routes, but do not guarantee absence of tail regression under arbitrary load.

After timed series — separate small group in same disposable stack: absent/zero/deleted root exact A/B, 6 ephemeral reply creates + deletes and 24 direct thread/directory reader checks concurrently scheduled, 5 overlapping observations (count 1/2/3). All responses root count equals top-level, settled exact A/B body, 16 removed-member/outsider denials across both workers. No forced internal SQL interleaving or whole-page snapshot claim. Independent full offline unit 210 passed +112 subtests (12 known synthetic JWT short-key warnings), targeted 17 PASS, Ruff/diff clean; native broader disposable suite 423 +112 and 4 targeted browser PASS (not full release gate). Independent API-only used pinned QA Python with PyOTP2.12.5; subsequent full gate uses pinned Node26. Native build used Node20.20.2 below some requirements, so not a complete release frontend gate.

Final independent elapsed 145.011 s, min RAM20.76 GiB / disk152.12 GiB, max load1 4.27, swapΔ0, guards not triggered. All generated resources cleaned. One disposable stack at a time, no production/high VU/true cold cache. Result confirms eliminating duplicate count in extreme synthetic, **not** production SLA, user-visible speedup for arbitrary threads or `/changes` acceleration; candidate clears for full regression gate.
