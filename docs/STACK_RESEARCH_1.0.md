# Исследование стека после Messenger 1.0 (Vikunja №46)

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/STACK_RESEARCH_1.0.md) ([локально](en/STACK_RESEARCH_1.0.md)) · **Русский**

**26.12.2026 · исследован исходный код `v1.0.0`, `4bb73bee211fbb0fc6774602538bf4d4a702c5b1`.** Основной checkout не менялся. Тесты ниже — только два небольших синтетических контейнера на локальном QA-компьютере с сетевой изоляцией, tmpfs, без production-данных и без изменения серверных настроек. Это результаты исследования, а не утверждение о завершённой продуктовой оптимизации.

## Решение и приоритеты

| Порядок | Самостоятельная задача | Зачем | Граница |
|---|---|---|---|
| 1 | PostgreSQL: измерить запросы и bloat на воспроизводимой синтетике, подготовить диагностический runbook | Малые затраты, объективные данные для оптимизации | Не запускать автоматический REPACK, не менять конфигурацию VPS |
| 2 | React 19.3: прототип спокойных переходов для **одной** панели на mobile | Видимое улучшение удобства при низкой архитектурной цене | Отдельный UX-релиз после завершения визуального редактора; ни API, ни схемы, ни глобальной навигации |
| 3 | Redis: измерить восстановление realtime в текущем QA `faults`/двух API workers, затем опциональный эксперимент с устойчивым invalidation-каналом | Возможное уменьшение задержки восстановления, а не ускорение обычной отправки | Не заменять источник истины, вебхуки, сессии, presence или существующий Pub/Sub до доказанной выгоды |
| Отложено | REPACK в рабочей среде, event bus общего назначения, Redis Search/JSON/vector/bitmap, push вместо существующей доставки | Нет доказательства текущей потребности | Возврат к задаче только по наблюдаемой проблеме и отдельному плану |

На 26.12 официальные [PostgreSQL versioning policy](https://www.postgresql.org/support/versioning/) и [релизы Redis](https://github.com/redis/redis/releases) показывают PG 19.0 (поддержка до 19.11.2031) и Redis 8.12.2 (security release). [React 19.3 release](https://react.dev/blog/2026/09/09/react-19-3) подтверждает стабильность ViewTransition. В репозитории уже закреплены PG 19.0-r1, Redis 8.12.2-r1, React/ReactDOM 19.3.1 (npm lock), redis-py 8.2.1 (Python lock). Новые зависимости и ещё один major-upgrade для исследования не нужны.

## 1. PostgreSQL 19 — сначала диагностика, затем осторожная эксплуатация

Новое встроенное `REPACK (CONCURRENTLY, ANALYZE)` возвращает место ОС при переписывании таблиц; улучшения планировщика, FK-проверок, autovacuum и асинхронного I/O также действуют без переписывания приложения. См. [release notes 19](https://www.postgresql.org/docs/19/release-19.html) и [REPACK](https://www.postgresql.org/docs/19/sql-repack.html).

В Messenger особенно интересны:
- `chat_messages`: история, редактирование/soft delete, индексы по chat/thread/id; большинство soft-deleted строк всё ещё живы, REPACK не удалит их по бизнес-правилу и не уменьшит прикреплённые медиа.
- `message_delivery`: на каждом изменении сообщения обновляется позиция, индекс (chat_id, version); `app/repositories/chat/delivery_repo.py`, `app/models/delivery.py`. Возможный churn.
- `outgoing_deliveries`: bounded worker и удаление terminal записей через 7 дней (`app/services/outgoing_webhook_worker.py`), индекс готовности (state,next_attempt_at,id).
- `chat_message_reactions`, `chat_members`: частые изменения. Не добавлять индексы наугад.
- Поиск сейчас обрабатывает доступный ciphertext ограниченными страницами: SQL отбирает кандидатов с membership JOIN, приложение дешифрует до 250 кандидатов/32 параллельно, затем повторно проверяет ACL. `app/repositories/chat/search_repo.py`, `app/services/search_service.py`. PG FTS/GiN/pg_trgm по зашифрованному тексту не выдадут обычный поиск; plaintext индекс нарушит выбранную защиту хранения. Не внедрять.

**Следующая задача:** собрать на отдельном синтетическом стенде 100k–500k сообщений, 100–1000 чатов, несколько распределений активности (много небольших/один длинный чат), удалений/правок/реакций/доставок. Измерить отдельно cold/warm, 3 повторных прогона одного seed; history pagination, /changes, список чатов, поиск с ACL, claim_next. Для SQL — `EXPLAIN (ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON)` только на disposable-синтетике, decryption отдельно. Для HTTP/WS — p50/p95/p99, ошибки, DB CPU/time/block reads, размер таблиц + индексов, WAL, peak disk, lock waits. Дешёвые агрегаты для диагностической команды (без текста сообщений, идентификаторов пользователей и запросов в публичном отчёте):

```sql
SELECT relname, n_live_tup, n_dead_tup, n_tup_upd, n_tup_hot_upd,
       pg_total_relation_size(relid) AS total_bytes,
       pg_relation_size(relid) AS heap_bytes,
       last_autovacuum, last_autoanalyze
FROM pg_stat_user_tables
ORDER BY total_bytes DESC;
```

[PG monitoring statistics](https://www.postgresql.org/docs/19/monitoring-stats.html). `n_dead_tup` — оценка, не точная величина возвращаемого места; не выдавать проценты за измеренный bloat. Отдельно измерять возможную экономию после обычного VACUUM/ANALYZE. Предпочтение минимальным изменениям: исправить только доказанно медленный план; не менять схему/cluster order или tuning ради самой новой версии.

Предлагаемый критерий изменения индекса/query: p95 целевого запроса лучше ≥20% на двух реалистичных распределениях и той же выборке, нет ухудшения p95 отправки >5%, память/диск/время backup в пределах прежней эксплуатационной вместимости; ACL/история/пагинация неизменны. Если выгода не воспроизводится — оставить код.

**REPACK только по необходимости:** планировать отдельное обслуживание после доказанного значимого блоата (например, оценка ожидаемой экономии ≥25% и достаточно абсолютного места, чтобы оправдать обслуживание), а не в cron. Официальное ограничение: даже concurrent режим переписывает heap+индексы, может потребовать временную сортировку, сохраняет параллельные изменения на диске и использует replication slots. Есть короткий финальный ACCESS EXCLUSIVE и потенциальное ожидание блокировок. Старые snapshots могут наблюдать пустую таблицу после swap: это не полностью MVCC-safe. Проверять долго живущие транзакции, тип таблицы/PK, `max_repack_replication_slots`, бюджет WAL и ресурсов, не совмещать с миграцией или backup. В отдельной операционной задаче предусмотреть резервную копию/проверенное восстановление, бюджет свободного места как минимум размер таблицы+индексов плюс измеренный WAL/sort/temp и safety reserve, ограниченные lock/statement timeout и abort/мониторинг прогресса; не обещать отсутствие блокировок. На маленьком сервере с нормальным объёмом данных нет причин делать это сейчас. Важный результат локальной проверки: команда работала с `wal_level=replica` и `max_repack_replication_slots=5` на точном PG19-образе; не было необходимости в глобальном изменении wal_level.

### Фактическая лёгкая проверка PG19 (local-only, выполнено)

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

Вывод: exact PG 19.0, 500 строк, sum=501000, checksum=dac672950fb2c0c39b89054edfdfb34c до/после; 720896 → 335872 bytes (−53.4%). Это искусственно раздутый heap с 75% удалённых записей; результат не означает аналогичной экономии на реальной БД и не проверялся под конкурентной нагрузкой.

## 2. React 19.3 — переходы, но не глобальный rewrite

[React 19.3 release](https://react.dev/blog/2026/09/09/react-19-3), [<ViewTransition>](https://react.dev/reference/react/ViewTransition), [startTransition](https://react.dev/reference/react/startTransition), [useSyncExternalStore](https://react.dev/reference/react/useSyncExternalStore).

Приложение использует Zustand; `frontend/src/store/chatSlice.js:setCurrentChat` синхронно меняет `currentChat`, очищает состояние предыдущего чата и повышает `chatVersion`. `frontend/src/pages/ChatPage/ChatPage.jsx` рендерит `Conversation key={version}`; CSS mobile скрывает sidebar или chat-area. ChatWindow связывает abort/race guards, unread/read, редактор, список и треды с актуальным chatVersion. Внешнее состояние React нельзя гарантированно перевести в неблокирующий Transition обычным `startTransition(() => store.setState(...))`: React может повторить обновление блокирующим. `useDeferredValue(currentChat)` опасен для соответствия заголовка, ACL, composer/sending и истории. Не задерживать само переключение, ошибки, закрытие/отзыв сессии или очистку защищённого контента. Не менять глобальный store ради косметики.

**Небольшой прототип:** после #38 выбрать одно локальное state-переключение, например информационная правая панель (`showContactPanel` / `showGroupInfo` в Conversation). Опционально простой enter/exit 100–160 ms для панели, `default="none"`, без update-анимации на каждое WS-событие. Пользовательское nonurgent нажатие вызывает локальный React setState внутри transition; urgent закрытие/сброс при смене чата остаются немедленными. Не оборачивать весь workspace или старое переписываемое сообщение в snapshot-анимацию (возможна визуальная задержка очистки приватных данных). Не давать повторным view-transition-name конфликтовать. При unsupported API или `prefers-reduced-motion: reduce` прямое переключение без анимации. React управляет browser transition сам, не смешивать с ручным `document.startViewTransition`. Thread/чат навигацию исследовать отдельно, если этот ограниченный прототип полезен.

В браузерном прототипе измерять click-to-correct-panel/readiness/input responsiveness (performance marks на пользовательском действии и фактическом DOM), p95 по ≥30 циклам на desktop и mobile emulation, отсутствие длинных блокирующих задач и visible jumps, субъективно понятный переход. Gate: no regression p95 >10% / >16ms (берём более строгую границу), события клавиатуры не теряются, нет screenshot/DOM прежнего чата после revoke/logout, enter/exit завершается без зависания, reduced-motion и unsupported API — функциональный fallback, фокус после Escape/Back, scroll/unread/черновик прежние; rapid A→B→C, перестановка чатов под WS, разрешённый/отозванный чат, длинная история, resize/rotation, mobile keyboard, dark/light. `tests/browser/interface.py`, `threads.py`, `unified_composer.py`, `long_history.py`, matrix 4 профиля + axe; физический Android/iOS отдельно (эмуляция не равна устройству).

**Проверка экспорта выполнена** в существующей отдельной QA-сборке 1.0 на lock 19.3.1 (Node26):
```bash
# В disposable frontend snapshot после чистой установки npm lock, не в основном checkout:
node --input-type=module -e 'import * as R from "react"; console.log(R.version, String(R.ViewTransition), typeof R.startTransition)'
```
Получено `19.3.1 Symbol(react.view_transition) function`. В старом локальном `frontend/node_modules` обнаружен React 19.2.4 без экспортируемого ViewTransition, несмотря на lock 19.3.1. Использовать воспроизводимый изолированный `npm ci` по правилам существующей QA, не опираться на старый кэш. Визуальный прототип не реализован и UI-тесты здесь не запускались.

## 3. Redis 8 Streams — опциональный durable hint, не ещё одна БД

[Pub/Sub](https://redis.io/docs/latest/develop/pubsub/), [Streams](https://redis.io/docs/latest/develop/data-types/streams/), [idempotent production](https://redis.io/docs/latest/develop/data-types/streams/idempotency/), [XADD](https://redis.io/docs/latest/commands/xadd/), [AOF persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/). IDMP (с 8.6) защищает от повторного добавления записи с тем же (producer, idempotency ID) в пределах настроенной retention карты. Это не exactly-once обработка, не доказательство доставки каждому браузеру и не защита от дубля HTTP после потери ответа. `IDMPAUTO` опасен при двух самостоятельных одинаковых событиях — предпочтителен явный уникальный event ID. Срок и максимальный размер карты ограничены; смена XCFGSET очищает карту. AOF по умолчанию допускает потерю последних записей при аварии. Redis 8.12.2 с AOF уже в Compose, не переводить глобально на appendfsync always без отдельного измерения.

Текущее решение Messenger уже имеет важные guarantees:
- `app/ws/pubsub.py`: broadcast по всем API workers через `ws:events:v2`; offline queue только IDs, максимум 50, TTL 300с. При сбое publish — bounded resync hint и reconciliation. `drain_inbox` снова проверяет актуальное членство и удаление.
- `app/services/message_service.py` + `DeliveryRepo`: PostgreSQL cursor и client_id для идемпотентной отправки в транзакции, включая изменения/tombstones. `frontend/src/realtime/sync.js` + `useWebSocket.js`: reconnect/periodic reconciliation/refresh, поэтому временная потеря Pub/Sub не означает потерю сообщения из истории.
- `app/services/outgoing_webhook_service.py` уже транзакционно записывает IDs в PostgreSQL `outgoing_deliveries`; worker с `SKIP LOCKED`, проверкой актуальности target/ACL, max 3 попытки, max age 1h, cleanup через 7 дней. Внешний endpoint должен дедуплицировать по delivery_id. Redis Stream поверх этого outbox сам по себе не даёт нового product value.
- Presence, rate limits, auth/session revocation, online contacts — отдельные, не заменять. Redis AOF/RDB/новые streams входят в эксплуатационную поверхность. Не складывать decrypted content, имена/PII, URL вебхуков, ключи, access tokens или список откровенно приватных данных в persistent stream; ограниченные идентификаторы сами являются чувствительными метаданными, ограничить доступ/retention. Не добавлять Redis Search/vector/JSON для ciphertext или модулей без спроса.

**Сначала измерение:** в существующем local-only QA (`tests/local/test_faults.py`, два Uvicorn, Toxiproxy, `test_resubscribe.py`, `tests/client/realtime.test.mjs`) воспроизвести:
1. API crash между SQL commit и Pub/Sub, сеть Redis падает и возвращается, клиент остаётся подключён; доставка/recovery visible events в обоих workers. Записать время от commit до верного UI и p95 восстановления, отдельно случай переподключения браузера.
2. Loss response/duplicated/out-of-order notification, redis restart, trim gap, сессия/членство отозваны до replay, удаление/редактирование после send, несколько вкладок, треды/упоминания, 100 VU через уже существующий highload при отдельном запуске. Зафиксировать baseline полного SQL reconciliation.
3. Только если потеря realtime заметна и дополнительная доставка действительно нужна, прототип opt-in `ws:invalidate:v1` (IDs/version only, отдельный namespace; no direct client API). Начать с небольшого PG outbox invalidation-записей в той же транзакции, где фиксируется изменение; stable event UUID/ID, SQL источник истины. `XADD IDMP` с неизменным логическим producer namespace и event ID; не генерировать producer ID из PID процесса. Событие может быть отправлено повторно после истечения окна и при восстановлении backup, обработчики идемпотентны и используют проверенные версии. Сохранить существующий happy path Pub/Sub; stream только дополняет recovery. Для broadcast каждый API worker читает собственным cursor (у одного общего consumer group событие уходит одному worker; только выделенные фоновые jobs подходят для common group). Если cursor был вне retention, resync через проверенный HTTP/DB, не гадать о пропусках. Coalesce hints, перепроверять current session+membership, не дублировать пользовательские уведомления после replay (legacy sync remains source). Не ставить global replay на дорожку передачи plaintext.
4. Ограничения прототипа: жёсткий cap на записи (для старта до 10k) и возраст (например, 300с), чистка по времени и длине, ограниченные batch/cursor, AOF/rewrite и память измеряются; maxsize/duration IDMP выбирать по измеренному времени восстановления/mark-delay/скорости, например duration 300 и maxsize 1000 только если rate × max mark-delay < cap. Срабатывание cap обязано переключать на полную сверку, не скрывать пропуск. При restart or Redis outage приложение продолжает sync как было и fail closed при недоступности зависимостей.

Gate: прежний обязательный набор ACL/idempotency и API contracts, zero потерянных **committed** сообщений/редакций/реакций/прочитанности, zero чужих данных/уведомлений/двойных эффектов после replay; при пропуске stream успешное штатное восстановление. Измеримый выигрыш: p95 visible recovery минимум вдвое быстрее baseline или p95 ≤3с после восстановления транспорта при одинаковой нагрузке; p95 отправки не хуже >5%, p95 WS happy path не хуже >10%, без ошибок, bounded RAM/AOF (например, incremental RAM ≤8 MiB и stream metadata budget ≤32 MiB на том же синтетическом 100 VU профиле; это проектные цели, не текущие измерения), нет дополнительных опасных блокировок. Если baseline уже проходит целевую задержку, не вводить новый outbox/consumer. Отдельный code review для схемы, migration/backup/restore, ACL, нагрузка, fault profile; не заменять delivery source.

### Фактическая лёгкая проверка Redis 8.12.2 (local-only, выполнено)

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

Результат: версия exact 8.12.2, одинаковые producer+iid вернули одинаковый stream ID, длина 1; отдельный producer добавил вторую запись; два consumer group workers получили по одной записи и pending=2 (не broadcast). После **чистого** AOF restart тот же ID и длина 2. Проверен API redis-py 8.2.1: `Redis.asyncio.xadd(..., idmp: tuple[str, bytes] | None = None)` и наличие `xcfgset` (inspect.signature, exact QA venv), стороннюю библиотеку добавлять не нужно. Тест не является power-loss доказательством и не тестирует retention expiry; тестовые `appendfsync always` и tmpfs не предлагаются как прод-настройка.

## Ограничения исследования и дальнейшие задачи

Не проверялись живая нагрузка/размер рабочей БД, физические телефоны, реальный production outage, конкурентные работающие запросы во время REPACK, реализация Stream в app и браузерный ViewTransition в end-to-end. Такие проверки — отдельные задачи, только после фиксации baseline и в существующем disposable QA. Режимы: `tests.local.runner faults`, `load --load-max 100`, `browser-matrix` (см. `tests/local/README.md`), по одному тяжёлому профилю. Не поднимать второй параллельный тяжёлый тестовый стек и не менять рабочий сервер для исследования. Все синтетические контейнеры выше завершены; данных и исходников установки не касались.
