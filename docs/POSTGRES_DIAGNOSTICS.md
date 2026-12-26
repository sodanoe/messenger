# PostgreSQL 19: безопасная диагностика и воспроизводимый baseline

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/POSTGRES_DIAGNOSTICS.md) ([локально](en/POSTGRES_DIAGNOSTICS.md)) · **Русский**

Задача развития после Messenger 1.0, №48. См. [исследование стека](STACK_RESEARCH_1.0.md). Этот runbook **не запускает обслуживание БД**, не меняет schema/index, migration, autovacuum, wal_level, параметры рабочего сервера. Для диагностики живых данных использовать только разрешённый оператором read-only сеанс с ограничением времени; нагрузочные и `EXPLAIN ANALYZE` проверки — исключительно на disposable-синтетике.

## 1. Небольшой воспроизводимый тест на локальном QA-компьютере

Используется текущий `tests.local.runner`: снимок исходников без локального .env, новые контейнеры PostgreSQL 19.0/Redis 8.12.2, две API-службы, случайные credentials, разные loopback-only порты, временная QA-директория и marker. Профиль проверяет guard перед работой, отказ при отсутствии флага runner/ID его контейнера, PG major 19 и наличие ровно bootstrap-администратора в свежей БД без чатов и доставок **до создания synthetic аккаунтов**. Основной checkout не меняется, установленные volumes не используются. Нет опции передать DSN/чужой сервер; не конструировать marker вручную. Внешние webhooks отключены. Runner удаляет только созданные им контейнеры, API и временную workspace. Запускать по одному тяжёлому профилю, не на VPS.

Подготовка Python/Node/Docker согласно [local QA](../tests/local/README.md). Минимальная проверка harness (не нагрузочный тест):

```bash
PYTHON=.venv-local-qa/bin/python bash tests/local/postgres_baseline_smoke.sh
```

Контрольный baseline двух отдельных распределений:

```bash
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 10000 --pg-chats 100 --pg-samples 10 --pg-distribution balanced
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 10000 --pg-chats 100 --pg-samples 10 --pg-distribution skewed
```

Размеры 100k / 500k и до 1000 чатов — только отдельный согласованный локальный прогон с контролем диска/памяти, не одновременно с full/faults/load:

```bash
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 100000 --pg-chats 250 --pg-samples 15 --pg-distribution skewed
```

Варианты `--pg-messages 1000|10000|100000|500000`, `--pg-chats 20|100|250|500|1000`, минимум 10 сообщений на чат; `--pg-distribution balanced|skewed`, `--pg-samples 3|5|10|15`. Seed 0…2⁶⁴-1. 500k не является обещанием выдерживаемой рабочей нагрузки. Сравнение на одной и той же версии, seed, размере, распределении, ресурсах и свободном компьютере, не смешивать разные профили.

## 2. Что делает профиль

- Создаёт трёх обычных пользователей через реальный API v1 (admin login, invite, register, profile); дополнительные синтетические пользователи и бот, группы с различными memberships, отдельная закрытая группа outsider. Быстро заполняет только новую БД binary COPY, не вызывает API отправки для каждой seeded строки. Корректный AES-GCM ciphertext генерирует текущая функция приложения с реальными случайными nonce/временным ключом. Уровень случайности структуры воспроизводим; криптографические байты и UTC время churn/claim по определению отличаются. Случайная перемежаемость чатов, разнообразие длин, thread anchors/replies, soft-deleted строки, delivery versions и реакции. В skewed половина оставшихся после минимального заполнения сообщений находится в одном hot-чате; остальные распределены между небольшими группами. Seed fixture только групповой, без файлов, direct-contacts, массовых membership-операций и настоящих входящих вебхуков; результат не заменяет полную QA.
- Создаёт ограниченную synthetic очередь outgoing deliveries (до 2000 записей, pending/terminal), имеющую известную готовую запись. В worker не вызывается доставка и ни один HTTP target. Для readiness SELECT из `claim_next` подменена только локальная SQLAlchemy session на recorder: fake scalar(None) заставляет метод завершиться без UPDATE/commit. Используется **фактический** query builder, а не дублированный вручную SQL.
- Записывает before_churn/after_churn отдельные измерения. Churn меняет примерно 20% сообщений в первых 90% истории (на фиксированном остатке ID, исключая thread roots/replies), приблизительно половину выбранного подмножества soft-delete, обновляет delivery versions, удаляет часть synthetic reactions и добавляет другие. После заполнения/churn выполняется ANALYZE только на disposable. Эти изменения моделируют churn, не являются нагрузкой параллельных реальных отправок.
- Планы: actual SELECT из ChatRepo списка, MessageRepo latest/older/hot/ordinary/denied history, thread history/list, DeliveryRepo page и SearchRepo global/scoped candidates; readiness SELECT worker. Каждая SQLAlchemy Core выборка измеряется отдельно от HTTP: first pass + warm повторения, число строк, nearest-rank p50/p95/min/max. Весь EXPLAIN выполняется с ANALYZE, BUFFERS, WAL, SETTINGS, FORMAT JSON, TIMING OFF **только** в disposable DB. Обычные probe-транзакции read-only, ограничены statement/lock timeout, rollback; только lock-bearing SELECT worker выполняется в специально обозначенной read-write транзакции с rollback, без записи. EXPLAIN выполняется после первого измерения для того же bound SQL, без сериализации bind variables.
- HTTP: реальный versioned API через loopback, chat list, timeline latest/older, thread history, changes, global encrypted search. Не mark_read. Проверяются точные synthetic membership, корректные IDs, расшифрованный marker, pagination/order, thread anchor и принадлежность change tombstones. В каждой фазе восемь 403-проверок доступа к чужим chat/history/changes/thread/search (оба пользователя) и глобальный поиск outsider подтверждает видимость только его группы; SQL history_denied возвращает 0 строк. Не ослаблять проверку при timeout/ошибке; исправить или описать причину.
- First-pass время не равно cold-cache: seed/ANALYZE уже прогревают таблицы; warm repeats описательны, не production SLA. Не очищать глобальный OS cache ради проверки на компьютере пользователя. HTTP включает SQL, ACL, дешифровку, rendering/JSON; SQL Core отдельно включает fetch rows, но не полный ORM/render path. Для сравнения прогонять каждый вариант минимум трижды в одинаковых локальных условиях.

Артефакт `.qa-results/run-*/postgres-baseline.json`: seed/размер/распределение/версия PG, phases, churn counts, p50/p95, счётчики таблиц/индексов, cumulative DB read/hit/temp/WAL/deadlock и категории wait-event до/после; whitelist чисел и структуры плана (Node Type/Relation/Index/Join/Strategy), без SQL text, filters/output/settings, bind variables, DSN, токенов, реальных имён, message content или ID пользователей/чатов. `run.json` содержит revision. Ошибки harness выводятся фиксированным типом/меткой без сырого exception SQL/HTTP. Обычные локальные runner API/log артефакты содержат только synthetic activity; перед публикацией отчёта проверить, что не публикуются журналы с временными credentials. Не переносить тестовый outbox или fixtures в живую БД.

Если p95 заведомо шумный в малой выборке, увеличивать число отдельных одинаковых прогонов, а не делать вывод по одной цифре. Не считать уменьшение времени после churn доказательством пользы: меняется доля live rows, статистика, прогрев. Не сравнивать first_ms и warm p95 как эффект оптимизации.

## 3. Read-only диагностика живой инсталляции (только с разрешения оператора)

Пример ограниченного SQL сеанса с уже выданными минимальными правами мониторинга (не путать с disposable runner, не передавать DSN или реальные credentials в командной строке/чат):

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

Не расширять права диагностики ради получения текста запросов, usernames или данных сессионных таблиц; не сканировать содержание сообщений. Счётчики накопительные и оценки могут задерживаться; `n_dead_tup` **не** равен байтам, которые можно освободить. Сбор может завершиться timeout/permission denied: не снимать ограничения, определить причину. Измерять рост размера и счётчики во времени, сопоставлять с реальными симптомами и разными нагрузками. Дисковое свободное место наблюдать отдельно от DB table sizes; медиа не освобождаются переписыванием таблиц.

[PG19 cumulative stats](https://www.postgresql.org/docs/19/monitoring-stats.html), [EXPLAIN](https://www.postgresql.org/docs/19/sql-explain.html), [REPACK](https://www.postgresql.org/docs/19/sql-repack.html).

## 4. Решение об оптимизации и обслуживание

1. Если воспроизводимого узкого места нет, **ничего не менять**. Выбор индекса/запроса — отдельный changeset только after baseline; изменение p95 целевого запроса ≥20% на двух распределениях, p95 отправки не хуже >5%, прежние ACL/история/курсор/медиа и допустимые storage/backup. Проверить SQL baseline + HTTP, standard unit/client/browser, migration/backup/restore если меняется схема. Для p95 отправки нужен существующий `load` профиль с API/WS, сам этот read baseline его не измеряет.
2. Если есть рост размеров, сначала изучить ordinary autovacuum/ANALYZE и реальную долю soft-deleted (логически живых) строк. Не автоматизировать `REPACK`, `VACUUM FULL`, `CLUSTER`, изменение fillfactor/tuning или глобальные настройки. Операция не удалит бизнес-архив и не уменьшит медиа.
3. REPACK только как отдельная согласованная операция после измеренного заметного и достаточного абсолютного выигрыша: документировать fresh verified backup/restore, доступное место ≥ table+indexes + измеренный WAL/sort/temp + reserve, slots/memory, отсутствие долгоживущих snapshots/DDL/backup, время/lock limits, мониторинг прогресса и план отмены/проверки целостности. Даже concurrent вариант берет ACCESS EXCLUSIVE в конце; в PG19 не MVCC-safe для preexisting snapshots. Тестировать отдельно concurrent writes, старый snapshot, lock wait, abort, контрольные суммы и disk peaks **только** на disposable. Не запускать на VPS из этого runbook и не обещать zero blocking.
4. Redacted aggregate report и воспроизводимая команда достаточны для следующего решения; не публиковать реальные query binds, plaintext, EXPLAIN filters или секреты. Пока нет измеренной выгоды, production code/schema остаются неизменными.

## 5. Первый фактический baseline harness (26.12.2026)

Кандидат №48 на основе исходников `5f13d3386522c3967a0e84a6e81fdaa25acb20c5`; PG version_num=190000, seed=48. **Три последовательных disposable прогона завершились успешно (exit 0)**, все созданные контейнеры удалены. Для каждого обе фазы прошли: 11 SQL probes с настоящим EXPLAIN JSON, 6 versioned HTTP endpoints, 8 ACL denials и global outsider search в каждой фазе. Итого 66 планов, 36 наборов endpoint measurements и 48 подтверждённых отказов 403. Redacted JSON всех трёх проверен: нет raw SQL/expression fields, URL/DSN, токенов, synthetic usernames или текста marker.

| Синтетика | Сообщений на чат | Warm samples | Churn: изменено сообщений | SQL chat-list p95 до → после, ms | HTTP p95 диапазон за обе фазы, ms |
|---|---:|---:|---:|---:|---:|
| Smoke 1000/20 balanced | 50 | 3 | 149 | 1.607 → 4.640 | 50.862–75.097 |
| 10000/100 balanced | 100 | 10 | 1540 | 7.623 → 16.597 | 58.888–156.689 |
| 10000/100 skewed | 55–4510 | 10 | 1527 | 11.313 → 20.183 | 61.506–162.759 |

Наблюдения, а не утверждения о bottleneck в рабочей инсталляции:

- Chat-list план в 10k fixtures содержит full scan synthetic `chat_messages` и коррелированные подзапросы latest messages; стоит сравнить на 100k–500k с более реалистичным здоровым индексом/планом, но без внедрения наугад. При 10k обычные authorized history/changes SQL p95 в этих прогонах до ~12ms; p95 HTTP имеет заметный разброс (auth/render/decrypt/network/runtime).
- Defensive SQL history-denied (прямой вызов repository, **не отказ HTTP API**) в skewed вернул ровно 0 строк, однако warm p50=400.288/332.507ms и p95=411.710/344.756ms до/после churn. First-pass EXPLAIN показал membership JOIN последним: 3635/3314 просмотренных строк hot timeline, 7743/11070 shared hits (balanced denied: 2 hits, p95 1.810/5.458ms). EXPLAIN Execution Time 11.051/18.280ms значительно меньше warm fetch timings: возможны различия prepared plan, повторов или runtime; причина не проверена. EXPLAIN выполняется после первого измерения и может не совпадать с планом после многократного выполнения prepared statement. Реальный API предварительно проверяет membership, и все проверки 403 прошли; latency отказа API не измерялась. ACL не обходится, это повод отдельно исследовать guard/predicate и планирование, а не утверждать эксплуатационную уязвимость или ослаблять проверку.
- Синтетический churn balanced увеличил total_bytes `chat_messages` с 3923968 до 4685824, `message_delivery` с 1589248 до 1941504, число dead tuples статистически выросло примерно на 1540. Это ожидаемый эффект контролируемых UPDATE, а не оценка освобождаемого места или повод выполнять REPACK.

Это по одному успешному прогону каждого распределения, не повторение одинакового профиля трижды, не проверка cold-cache, physical disks, высокой конкуренции, 100k/500k или рабочей нагрузки. Не обещать улучшение процентов на этих данных. Вывод: #48 поставляет пригодный локальный измерительный инструмент и runbook, но **не меняет код запросов, индексы, схему или серверные настройки**; сначала повторяемый target benchmark и отдельная задача, если выигрыш подтвердится.
