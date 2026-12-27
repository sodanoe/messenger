# Testing

**English** · [Русский](https://github.com/sodanoe/messenger/blob/master/docs/TESTING.md) ([local](../TESTING.md))

Tests create/delete data, alter login counters and write media. **Run integration and browser checks only on a separate disposable test stack, never on production.** Unit and Node tests do not require a live API.

## Local laboratory and CI

Heavy checks live in [tests/local](../../tests/local/README.md), including `tests/local/highload/`. Default deployment `pytest tests/` does not collect them or install optional dependencies. The runner starts disposable PostgreSQL/Redis, two API processes on random loopback ports, temporary credentials and media; checks an isolation marker, never reads the installation's `.env`, and removes only its own resources.

```bash
python3 -m venv .venv-local-qa
.venv-local-qa/bin/python -m pip install -r tests/local/requirements.txt
.venv-local-qa/bin/python -m tests.local.runner smoke
.venv-local-qa/bin/python -m tests.local.runner extended --seed 1147
.venv-local-qa/bin/python -m tests.local.runner coverage
.venv-local-qa/bin/python -m tests.local.runner load --load-max 100
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline --seed 48
.venv-local-qa/bin/python -m tests.local.runner realtime-baseline --seed 50
```

The separate `realtime-baseline` profile measures UI recovery during Redis/network gaps with two workers, actual frame reorder and ACL; see the [runbook](REALTIME_RECOVERY.md).

A separate local-only `postgres-baseline` profile measures actual SQL/HTTP read paths, ACL and controlled churn; see the [PostgreSQL diagnostics runbook](POSTGRES_DIAGNOSTICS.md). Do not run it alongside other heavy profiles.

GitHub Actions `QA` runs the portable `fast` profile on push/PR with read-only checkout and no server credentials. Schema, explicit ACL classification, stateful, Toxiproxy, k6, coverage, WebKit/Firefox/axe, scanners, actual upgrade from an earlier commit, and targeted mutmut use separate profiles; see [local instructions](../../tests/local/README.md) for pinned tools and reports in `.qa-results/`. Run load tests separately from other heavy checks. Thresholds are local baselines, not a production SLA.

### Rich-v1: separate ON/OFF gates (schema48)

Installation default rich writes OFF. Isolated runner explicitly enables ON for Python `fast`/`extended` (and ordinary rich backend checks) to avoid masking broken routes; `browser` runs full Python ON, then restarts **its own two** API workers OFF for existing Markdown browser `--suite all`; `browser-matrix` OFF. New profiles `rich-browser` ON (`--suite rich`) and `rich-browser-matrix` ON (`QA_RICH_MATRIX=1`, pinned axe-core/libraries) separately test real client. Before browser runner verifies capabilities from **both live** APIs, not merely requested env. Never enable production flag for QA.

```bash
# pinned local tooling and Node26, one disposable profile at a time
.venv-local-qa/bin/python -m tests.local.runner fast
.venv-local-qa/bin/python -m tests.local.runner extended --seed 60
.venv-local-qa/bin/python -m tests.local.runner browser
.venv-local-qa/bin/python -m tests.local.runner browser-matrix
.venv-local-qa/bin/python -m tests.local.runner rich-browser
.venv-local-qa/bin/python -m tests.local.runner rich-browser-matrix
```

Rich-v1 gate: shared golden `tests/fixtures/rich_v1.json` (15 valid/34 invalid) canonical/Unicode/bounds/URL/projection/mentions, raw duplicate/size/depth; key/AAD/tamper/swap/projection mismatch/CAS; actual API/WS rich direct/group/thread, style-only/retry/stale/revoke, old routes 409, OFF read/ON/OFF gates, reply/mentions/search/webhook/bot/attachment ACL, pagination/cursors/deleted/tombstones/reordered events and bounded replay/fanout. Verify populated47→48 exact old bytes, old binary refusal, downgrade/trigger, fresh bootstrap and matching-key restore. UI separately: actual Chromium/Firefox/WebKit/mobile emulation, caret/selection/IME/undo/style-only edit/list/code/paste/retry/drafts/attachment/thread/keyboard/axe; physical iOS/Android and real UX separate pilot. Full regression, backup/restore and operator deployment/activation gate mandatory, browser matrix not substitute for physical device or complete restore.

Backend-only synthetic evidence (before combined release gate): frozen backend 309 unit +112 subtests, 77 real message integration, 6 focused rich/upgrade/flag tests, 3 resource/replay/integrity; populated47→48 old bytes unchanged, true old startup refusal, downgrade/partial update refusal, ON/OFF read retained. Actual separate PostgreSQL logical `pg_dump`→`pg_restore` verified exact projection/doc ciphertext, trigger/revision, full preflight and wrong-key refusal, **not** complete selfhost/media backup/restore. Resource fixture: 210 rich docs (191,082 canonical bytes and 256 resolved mentions each), full pagination 100 roots/replies, history/changes/long thread, 20 legacy roots/40 MD messages unchanged; 6 concurrent reads across two API workers 3.129s total, max response 1,794,555 bytes, simultaneous workers RSS peak 355,636 KiB (~347 MiB combined, not whole stack). Small local synthetic bounds/ACL check, not production throughput/SLA. At time of writing combined real browser/full selfhost/physical restore and production not confirmed yet.

## Structure

```text
tests/
├── unit/                    # offline: контракты ASGI, токены, парсеры, файловые guards
├── integration/
│   ├── identity/            # аккаунты, аутентификация, контакты, блокировки, каталог
│   ├── conversations/       # личные диалоги, группы, каналы, роли, архив, избранное
│   ├── messages/            # отправка, идемпотентность, история, read receipts, треды, поиск
│   ├── media_files/         # фото, вложения, эмодзи и права доступа
│   ├── realtime/            # WebSocket, presence, доставка на несколько устройств
│   ├── runtime/             # Redis, атомарные лимиты, фоновые нагрузки
│   └── security/            # ACL, границы API и злоупотребления
├── client/                  # доменные Node-наборы + общий VM mock
├── browser/                 # Playwright: smoke, regression, performance
├── ops/                     # изолированные install, backup/restore, lifecycle, quota
└── support/                 # общие HTTP, WebSocket и media helpers
```

Unit tests cover OpenAPI v1/legacy contracts, safe errors, local documentation, cryptography and JWT compatibility, attachments, mention parsing, search, backup safety, headers and file lifecycle. Integration tests exercise the public API rather than internal functions.

## Running Python tests

From repository root:

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q tests/unit
```

Unit tests use safe default local values instead of reading the working .env; no server needed. For the full suite, isolated test stack supplies its own environment.

For integration, start **separate** PostgreSQL 19.0, Redis 8.12.2 on unused ports, API and temporary MEDIA_DIR. Set test-specific DATABASE_URL, REDIS_URL, MEDIA_DIR, JWT_SECRET, CRYPTO_KEY and test-admin password. Initialize the empty DB with python -m app.scripts.bootstrap_db, then start Uvicorn. For cross-worker tests use a second API backed by that same disposable DB and Redis.

The following commands illustrate ports of a temporary stack; the read prompt asks for the test administrator password. Do not copy these settings to a live installation.

```bash
# Пример: порты собственного временного стенда.
export BASE_URL=http://127.0.0.1:18000/api/v1
export SECOND_BASE_URL=http://127.0.0.1:18001/api/v1
export REDIS_URL=redis://127.0.0.1:16379
read -rsp 'Пароль тестового администратора: ' ADMIN_PASSWORD
export ADMIN_PASSWORD

python -m pytest -q tests                      # полный Python QA, как в серверном деплое
python -m pytest -q tests/integration          # только живой API и Redis
python -m pytest -q tests/integration/conversations
python -m pytest -q tests/integration/messages
python -m pytest -q tests -m unit
python -m pytest -q tests -m integration
python -m pytest --collect-only -q tests
unset ADMIN_PASSWORD
```

Cases requiring a second process report missing SECOND_BASE_URL. Full QA needs both APIs; the second must use the same test, not live, DB. Missing BASE_URL stops integration HTTP fixtures; Redis checks require explicit reachable REDIS_URL rather than silently skipping.

tests/integration/conftest.py provides client, admin_token, make_user and redis_client. Shared auth, get_chat, create_channel, send_message live in tests/support/api.py; image and WS helpers in support/media.py and support/realtime.py. Login-budget cleanup touches only test-specific accounts.

## Reproducible randomization and retries

Each Python QA run selects a random seed that is printed in the header and summary. Audited independent unit modules and selected integration files are shuffled; rate limit, race, performance and other cases keep their order. The `qa_rng` fixture derives a stable stream per node ID, independent of order and retries. Generated Unicode, attachment names, sizes, limit settings, IDs, dates and message variants supplement fixed regressions.

```bash
python -m pytest -q tests --qa-seed=312
MESSENGER_QA_SEED=312 python -m pytest -q tests/unit
python -m pytest -q tests --qa-seed=312 --qa-no-shuffle --qa-no-retry
```

Only explicit disposable loopback API/Redis endpoints on non-default ports enable up to two extra attempts for selected tests with fresh accounts. The entire test and function-scoped fixtures run again, not an individual HTTP POST. Only genuine `httpx.ConnectTimeout` or `httpx.ReadTimeout` during setup/call with successful teardown qualifies. Assertions, HTTP responses, security checks, cleanup failures and exhausted attempts still fail QA; every retry is reported as RERUN. Never run integration checks against production. The transport retry allowlist and shuffled modules live in `tests/support/qa.py`.

## Client tests

Node.js 24, without network/browser:

```bash
node --experimental-vm-modules --test tests/client/*.test.mjs
node --experimental-vm-modules --test tests/client/auth.test.mjs
node --experimental-vm-modules --test tests/client/realtime.test.mjs
node --experimental-vm-modules --test tests/client/threads.test.mjs

cd frontend
npm ci --legacy-peer-deps
npm run lint
npm run build
```

The 18 suites retained in 0.9.48 are auth, realtime, composer, media, conversations, threads, presentation, build_update, chat_files, draft_storage, message_permalink, notification_preferences, notification_target, pinned_messages, presence, saved_messages, search_filters and viewport. The authoritative list is tests/client/*.test.mjs. support.mjs creates an isolated VM and application mock for each test.

## Browser checks

Require test API, frontend (Vite preview or separate local stack), Playwright and Chromium:

```bash
python -m pip install playwright
python -m playwright install chromium

export WEB_URL=http://127.0.0.1:15173
export CHROMIUM_PATH=/path/to/chrome  # опционально
python -m tests.browser --suite smoke
python -m tests.browser --suite regression
python -m tests.browser --suite performance
python -m tests.browser --suite all
python -m tests.browser --suite all --list
python -m tests.browser --case threads --case mentions
# Или отдельный сценарий:
python -m tests.browser.workspace_style
```

- **Smoke:** long timeline, explicit reading, lost response, drafts and retry.
- **Regression:** desktop/mobile, channels, privacy, blocks, roles, archive, favorites, unread, threads, mentions, search, files/stickers, workspace/themes, drafts, update/version, lazy chunks including failure, admin/sessions, bots, webhooks, pagination and limits. tests/browser/__main__.py constructs the list and verifies it against the directory.
- **Performance:** 1000-message history and recovery after WS interruption; images, request counts and rendering of long threads.

Runner starts each scenario in a separate process and verifies all scenarios occur exactly once in all. Test login, user creation, images and cleanup helpers in tests/browser/support.py. Respect login rate limiting in repeated sign-ins. Only on a **self-owned disposable loopback stack** with explicit nonstandard API/WEB/Redis ports may --reset-isolated-login-counters be used: it resets known test-administrator/loopback keys only; default is no reset.

## Operational smoke tests

```bash
PYTHON=.venv/bin/python bash tests/ops/install_smoke.sh
PYTHON=.venv/bin/python bash tests/ops/backup_restore_smoke.sh
```

These create random Docker Compose projects with separate volumes, ports and keys. First: empty and repeated offline-install, Swagger/ReDoc, SPA security headers, immutable JS, no-store version.json, 404 missing chunk, key and history preservation. Second: backup/restore, decrypted messages, images, files, threads, search, roles, invalid old sessions and machine keys, cancellation of copied outgoing queue, rejection of corrupted backup, preservation of source through normal update. The real isolated 0.9.48 backup/restore/update also completed successfully (exit code 0): verified SHA-256 digest storage in PostgreSQL, rejection of an expired code, preservation of four valid personal codes in the source stack after a normal update, zero codes in the restored copy and rejection of an old code there. All temporary resources were removed.

tests/ops/attachment_lifecycle_smoke.py verifies physical file removal inside a disposable API container (see its header). tests/ops/quota_smoke.py requires loopback stack with MEDIA_STORAGE_LIMIT_MB=2, MEDIA_USER_LIMIT_MB=1 and MESSENGER_QUOTA_SMOKE=1.

## Adding tests and QA

- Choose domain-specific modules, not catch-all files. Regression case should reproduce the problem and minimum expected result.
- Use shared helpers/fixtures; do not import neighbouring test files.
- Create unique users/chats, clean own resources in finally and avoid dependence on execution order.
- Multiprocess checks use two API workers on shared test DB/Redis.
- Do not weaken tests for green CI. Record unit, integration, Node and browser separately.
- Server gate remains pytest -q tests. Development adds frontend build and Node/browser checks. Operational smoke checks are also required before a public release.

At 0.9.48, full local QA passed: **296 Python tests + 100 subtests, 91 Node tests and 46 browser scenarios**, including personal recovery. This result is from the isolated local stack; the separate operational 0.9.48 backup/restore/update also passed (results above). On the VPS, the same verified candidate 7bf5db4f1354 passed the repeated server gate with 296 + 100 subtests after an initial HTTPX ReadTimeout without weakening the test; three independent repeats of that test on the isolated local stack also passed. Tests are not equivalent to independent security assessment or an SLA guarantee. See [Pre-release audit (Russian)](../AUDIT_1.0.md).

### Outgoing webhooks: testing without external network access

Ordinary tests check mock DNS/IP/TLS/HMAC/redirects and API's default-disabled behavior. Full worker/queue simulation uses separate ASGI wrapper tests.support.fake_outgoing_app:app, **not** app.main:app. It accepts only explicit QA_OUTGOING_MOCK=1, reserved domain OUTGOING_WEBHOOK_ALLOWED_HOSTS=hooks.example.invalid, capture file QA_OUTGOING_CAPTURE within /tmp, and disposable local PostgreSQL/Redis on nonstandard ports. Initialize/migrate test DB then launch uvicorn with this wrapper and BASE_URL on its unused local port. Run python -m tests.support.outgoing_proof to create synthetic events and verify encrypted key storage, HMAC, durable ID queue, idempotence, 503 retry, no bot loops, revocation and cascades. It does not send real requests to recipients. Browser outgoing_webhooks scenario with same QA flag covers mobile enabled state, without flag verifies default-disabled state. Remove temporary DB, Redis and capture after testing.

### Seeding long history

long_history creates 1000 synthetic messages in disposable stack. To preserve the production rate limit, the test resets only its own temporary user counter every 200 messages after verifying explicit nonstandard loopback API/WEB/Redis ports. Separate integration tests verify shared counter's actual 429 and unchanged history; browser message_rate_limit reproduces 429, localized retry time and restoration of text with exactly one successful send.
