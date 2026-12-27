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

## 6. Отдельная ревизия query planning (№51, план проверки, не доказанный bottleneck)

В исходном #48 seed 48, 10k/100 skewed defensive repository history-denied уже на первом вызове был 394.843 ms до churn и 702.889 ms после, warm p95 411.710/344.756 ms. Отдельный EXPLAIN ANALYZE дал 11.051/18.280 ms. План реально возвращал 0 строк, но membership JOIN был последним после большого прохода hot timeline. API **не** вызывает этот SQL при уже известном отсутствии membership: `MessageService._require_history_access` использует `MemberRepo.get_single_member` (`uq_chat_member`), затем защищённый SELECT, затем ещё проверку перед ответом. Все 403 проверены, речь только о диагностике скорости, не об обходе ACL или доказанном DoS.

Возможные причины, пока не проверенные: reusable asyncpg prepared plan и PostgreSQL auto generic/custom selection после нескольких исполнений одного SQL shape, JIT при высоком cost, runtime/driver overhead, разный план отдельного EXPLAIN. В #48 перед denied исполнялись authorized hot latest и ordinary — тот же SQL с разными bindings; fresh denied-only connection может не воспроизвести старый результат. Для chat-list `ChatRepo.get_user_chats_with_details` использует коррелированные latest/incoming/timeline-incoming `id DESC LIMIT 1`; старый план при 10k содержал scan всей `chat_messages`, hash join и многократные backward PK probes. `(chat_id,thread_root_id,id)` полезен для timeline, но не полностью покрывает chat-wide latest; стоимость отдельного индекса или LATERAL rewrite ещё не доказана.

**Опциональный QA-only режим** (только тот же disposable guard, PostgreSQL 19, synthetic fixture, no real data, один стек за раз):

```bash
# Согласовать локальный слот. Не VPS, не параллельно с full QA.
for seed in 48 49 50; do
  for distribution in balanced skewed; do
    .venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
      --seed "$seed" --pg-messages 10000 --pg-chats 100 --pg-samples 10 \
      --pg-distribution "$distribution" --pg-query-study || exit 1
  done
done
```

Сначала одна smoke-пара seed48, затем независимые повторения, не смешивать before/after churn. Для контроля order effects порядок режимов внутри query вращается по seed/phase/query, при последующих сравнениях candidate/base чередовать порядок свежих стеков. `--pg-query-study` ограничен 1k/10k/100k, ≤250 chats, 10/15 samples; 100k — отдельное разрешённое окно, только если 10k установил механизм. 500k/100VU здесь не предусмотрены. Existing baseline остаётся прежним без флага.

- В каждой фазе сначала обычный baseline, затем exact repository SELECT для chat-list, authorized hot/ordinary, denied hot/ordinary, membership guard и denied после `samples+1` hot + `samples+1` ordinary authorized priming на **том же** физическом prepared statement. Каждый `auto`, `force_custom_plan`, `force_generic_plan` — новая физическая PostgreSQL connection из NullPool, одинаковый URL/dialect; `SET LOCAL plan_cache_mode` только в read-only rollback transaction, timeout 15 s, lock 2 s. Никогда не применять forced mode globally или к production.
- В каждой итерации сохраняются только время SQLAlchemy execute/fetch, driver boundary и разница (не точные server/ORM timings), счётчики pg_prepared_statements generic/custom и фактически выбранный тип; exact query text используется только как локальный lookup. Контроль прежнего имени/counter increment и идентичности результата в памяти; denied/guard строго 0 rows, authorized >0 и одинаковые ordered rows по режимам. Mixed priming фиксирует непрерывную последовательность счётчиков и timings. SQL/bind/name/rows не сериализуются. После **всех** timed вызовов выполняется `EXPLAIN ANALYZE EXECUTE` того же prepared statement (не новый самостоятельный SELECT); до этого EXPLAIN намеренно не вызывается, чтобы не изменять auto-plan counters. Его отдельный counter delta фиксирует фактический plan; могут отличаться от предыдущего вызова. Whitelist имени и synthetic аргументов допускает только driver-generated identifier, bounded ints и фиксированное `.bin`, любые другие значения отклоняются. Не экспортировать raw logs. JIT settings только boolean/numeric пороги и allowlisted JIT metrics; TIMING OFF может не вернуть разбивку JIT timing.
- `first` — новый backend/первое исполнение подготовленного statement, **не** cold shared buffers/OS cache: текущий seed/ANALYZE и основной baseline прогрели данные. Не сбрасывать системный кэш. В реальном HTTP API отдельно измерить serial 403 hot/private, строго текущий v1 forbidden envelope без строк/идентификаторов, и 12 mixed auth/list/history/denied запросов при concurrency=2; каждый response проверен на ACL, timeline/IDs/content. Bounded requests/s описывает только эту короткую синтетику, не нагрузочную ёмкость.

**Stop/go после результатов:** пока ничего не менять в `app`, schema/index или global PostgreSQL config. Сначала воспроизвести эффект на ≥2 из 3 независимых skewed runs; если fresh/mixed auto действительно меняет generic/custom counters и forced custom/generic дают существенное различие прямо в driver timing и exact prepared EXPLAIN, расследовать причину (план/буферы/JIT). Никогда не выводить причинность только из числа counter или отдельного EXPLAIN. Реальный denied HTTP timing — отдельный результат; если он остаётся быстрым, приоритет direct defensive SQL определяется реальной ценой, не объявлять HTTP vulnerability.

Далее отдельные **кандидаты**, каждый измерять независимо, только если подтверждён bottleneck: (1) uncorrelated membership EXISTS внутри того же SELECT с `ChatMessage.chat_id=chat_id` и точной парой `(chat_id,user_id)` (или дополнительный one-time guard; не удалять текущие pre/post ACL и `viewer_id=None` semantics); (2) для chat-list исследовать `LATERAL LIMIT 1` при сохранении empty/hidden/favorite, last incoming any thread vs timeline, deleted/media/order; (3) частичный `(chat_id,id DESC) WHERE is_deleted IS FALSE` только при доказанном пользующемся им плане на 100k и проверке размера/insert/churn/storage, не дублировать timeline index наугад. Не кэшировать membership/authorization или отключать актуальный check; не заменять timeline latest на global latest, не использовать speculative production-wide plan setting.

Go для отдельного патча: ≥3 matched fixture/seed runs, качественные планы+числа, устойчивый ≥30% выигрыш relevant warm p95 (для 400ms denied желательно ≥2×), все exact row/order/ACL/history/changes/thread/mentions проверки green, без устойчивого >10% ухудшения authorized latency/short mixed throughput сверх наблюдаемого разброса; индекс требует измеримого write/churn/space следствия. Если улучшение не воспроизводится, статистика шумна или ACL/semantic regress — не выкатывать. Повторять 100k только по согласованию. Первоначально hypothesis была открыта; фактический результат ниже.

### Фактический результат (27.12.2026, без product changes)

Exact base `337e3de`, три independent fresh runs каждого 10k/100 распределения: seeds 48/49/50, 10 warm samples per case/mode/phase, то есть 30 измерений на форму/phase. Все шесть run прошли, включая обе фазы churn, точное равенство ordered rows по режимам, все defensive denials 0 строк и HTTP ACL/403. Первоначальный тест с ошибочной legacy формой error envelope исключён; исправленная проверка требует exact v1 forbidden envelope без иных полей. Стек всегда disposable, cleanup подтверждён.

| Direct SQL warm p95, mixed authorized→denied (n=30 per mode/phase) | До churn | После churn |
|---|---:|---:|
| Skewed auto | 415.705 ms | 381.872 ms |
| Skewed forced generic | 432.922 ms | 353.078 ms |
| Skewed forced custom | 15.853 ms | 16.900 ms |
| Balanced auto | 2.310 ms | 3.015 ms |
| Balanced forced generic | 2.224 ms | 2.954 ms |
| Balanced forced custom | 5.610 ms | 5.150 ms |

**Причинность подтверждена на этой синтетике:** во всех трёх skewed auto mixed run переход на generic состоялся после 12 из 22 custom authorized вызовов до churn и 15 из 22 после, все 11 следующих denied executions — generic. Fresh denied-only auto оставался custom (p95 20.145/19.022 ms). Exact prepared EXPLAIN после mixed auto показал 537.682–578.506 ms до churn, 458.805–469.125 ms после; forced custom — 10.631–10.977/10.885–12.597 ms. Generic nested-loop reply outer join материализует большой набор hot-chat rows и отбрасывает 15.51–15.59M комбинаций до churn, 13.02–13.28M после, а membership всё ещё проверяется последним (0 строк). Custom использует PK lookup для reply; JIT отключён в этой среде, driver boundary соответствует outer latency. Никакого global force-custom: на balanced принудительный custom даже хуже generic.

Реальный HTTP отказ отдельно: hot 403 p95 по шести run и обеим фазам 45.067–48.006 ms, точный v1 envelope и нет данных сообщений; membership guard auto SQL pooled p95 ≤0.259 ms. Это подтверждает, что обычный API защищён предварительной проверкой, **не** утверждение, что задержка direct repository достижима обычным внешним unauthorized request. Bounded mixed burst ~31.7–38.7 requests/s, не capacity benchmark. Chat-list original SQL p95 7.106–16.155 ms, в focused fresh connections auto 15–22 ms; причинной пользы нового индекса на 10k не показано. Деферировать индекс/100k до отдельного запроса/осмысленной цели.

Следующий отдельный кандидат, затем проверенный ниже: uncorrelated same-statement EXISTS на точной паре bound `chat_id,user_id`, вместо единственного опционального membership join, при том же `ChatMessage.chat_id=chat_id`; unique membership даёт 0/1 эквивалент. Ожидаем one-time gate/InitPlan, при denied дорогие узлы actual loops=0. Все service pre/post guards, viewer=None path, filter/order/limit, media/reply/thread/pinned/changes semantics сохранить. Exact ordered row parity между прежним JOIN и новым EXISTS проверять на одной синтетической DB/снимке (не сравнивать случайный ciphertext между стеками), затем matched 3 seed A/B и targeted API regressions. Не внедрять до доказанной пользы и green safety.

### Кандидат one-time membership gate: результат A/B (27.12.2026)

Изменён только опциональный membership predicate в `MessageRepo.get_history_with_details`: uncorrelated same-statement EXISTS на `(chat_id,user_id)` при том же bound `ChatMessage.chat_id`; уникальность membership обеспечивает прежнюю 0/1 семантику. Ни service pre/post ACL, ни internal `viewer_id=None`, ни остальные projection/join/filter/order/limit, Redis/DB global config, schema/index не менялись.

На шести matched fresh synthetic run кандидата (seeds 48/49/50 × skewed/balanced, 10k/100), сравнивая с шестью базовыми run, все обе churn phases green. Mixed authorized priming→denied SQL warm pooled p95 (30 измерений на форму/phase/mode):

| Режим | До churn, base → candidate | После churn, base → candidate |
|---|---:|---:|
| Skewed auto | 415.705 → 0.293 ms | 381.872 → 0.342 ms |
| Skewed forced generic | 432.922 → 0.329 ms | 353.078 → 0.299 ms |
| Skewed forced custom | 15.853 → 3.481 ms | 16.900 → 2.761 ms |
| Balanced auto | 2.310 → 0.487 ms | 3.015 → 0.306 ms |
| Balanced forced generic | 2.224 → 0.372 ms | 2.954 → 0.307 ms |

Во всех 108 actual prepared denied plans (6 runs × 2 phases × 3 cases × 3 modes) `chat_messages` expensive scan nodes actual loops=0, join pairs=0, root shared hits≤2; membership index 0 rows. Mixed auto exact prepared EXPLAIN skewed 0.112–0.140 ms, а не 459–579 ms. Для authorized hot/ordinary 72/72 matched query plans совпали по `chat_messages` node/index/rows/loops и root shared hit count. Focused authorized auto warm p95 skewed hot 21.498→12.364/20.899→11.578 ms, ordinary 13.994→9.637/15.092→10.767 ms; forced generic сходен (hot 18.028→17.894/17.254→16.080 ms, ordinary 4.207→4.214/5.295→5.178 ms). Это улучшение defensive repository path, не обещание внешнего HTTP ускорения: сервис уже выполняет предварительный отказ.

Отдельный targeted suite 105/105 PASS. На rich synthetic fixture actual former JOIN (точная legacy membership join на том же repository statement c viewer=None) сравнивался с EXISTS в одной repeatable-read read-only DB: 63 comparison, 9 вариаций (all/latest-limit/timeline/cursor/thread/thread-cursor/IDs включая deleted/foreign-ID/empty IDs) × owner/member/outsider/viewer=None до revoke, member/owner/viewer=None после. Exact ordered projection keys + rows совпали, denied всегда 0, attachment/reply attachment/deleted reply target/thread/delivery semantics проверены. Actual history/pins/changes/thread/403 и existing message/read/search/mentions/saved/media/direct/group/channel regression suites green.

**Честная HTTP контрольная проверка:** в первых шести раздельных fresh stack сравнениях observed authorized hot history p95 до skew churn был `[62.814,65.033,64.285]→[68.168,71.357,74.031]` ms; в двух дополнительных чередующихся fresh matched seed48/49 (candidate→base, base→candidate) p95 `63.720→73.939` и `62.117→74.222` ms. Неизменённый chat-list после churn в тех же двух парах `64.354→97.524` и `64.373→80.744` ms. Эти результаты сохранены, не отброшены; раздельные stack перед HTTP выполняют резко различающееся количество тяжёлой SQL-работы, поэтому причинность по ним неоднозначна. Short mixed burst 12 requests/concurrency=2: в исходном skew before median requests/s 34.488→32.952, after 34.410→33.638; balanced before 34.485→34.696, after35.235→35.809. Это не capacity benchmark.

Чтобы изолировать эффект, выполнили отдельный bounded crossover: два fresh disposable stack (seed48, те же 10k/100 skewed) последовательно, разный порядок source/worker; один PG/Redis и общие fixture/token внутри каждого. SHA256 каждого snapshot подтвердил, что product file difference только `message_repo.py`, alembic и deploy идентичны; вторая ориентация поменяла источники работников местами. Реальные HTTP вызовы в строгом alternating порядке, 3 warmup +20 measured pairs на endpoint/phase/stack; всего 480 timed pairs, exact parsed response-body equality/ACL во всех, включая unchanged chat-list control и 403. Никаких product timing hooks, SQL warmup перед HTTP или нагрузочного параллелизма. Только local disposable, redacted reports.

| HTTP crossover pooled p95 (n=40 per arm/phase) | До churn, base → candidate | После churn, base → candidate |
|---|---:|---:|
| Authorized history | 70.035 → 67.853 ms | 71.009 → 68.361 ms |
| Unchanged chat-list | 81.216 → 80.190 ms | 79.371 → 78.755 ms |
| History cursor | 67.628 → 63.200 ms | 68.950 → 63.152 ms |
| Thread history | 81.800 → 77.485 ms | 69.408 → 71.792 ms |
| Changes | 71.235 → 67.306 ms | 64.247 → 63.762 ms |
| Actual denied 403 | 48.108 → 47.296 ms | 47.375 → 47.039 ms |

Наблюдается сильная разница около 39–41 ms между first/second request в паре вне зависимости от arm (как и в unchanged control); поэтому анализируем сбалансированный pooled p95 и медианы внутри одинаковой позиции, не misleading median per-pair relative ratios. Authorized history before first-position median 59.24→56.23 ms, second-position 20.91→16.84 ms; after first 69.39→66.09, second 31.16→27.55 ms. В каждой из двух ориентаций authorized history p95 не ухудшился, все тела совпали. Таким образом ранее наблюдавшееся отдельное HTTP ухудшение не воспроизвелось в контролируемом crossover; не обнаружено attributable authorized regression **в данном синтетическом измерении**. Не утверждаем конкретную сетевую причину эффекта порядка без отдельного теста. Это небольшая локальная выборка, не production SLA, не заявка на user-visible ускорение. Разрешение кандидата — на последующий полный regression gate; no new indexes / 100k / глобальных plan settings. Все временные DB/Redis/workers/volumes закрыты.

## 7. Большой синтетический capacity baseline (№56, 27.12.2026)

Messenger 1.2.0 exact `54d60ca`, schema47, PostgreSQL 19.0 / Redis 8.12.2, seed48, 100 групповых чатов, skewed, 10 warm samples на фазу; два отдельных disposable run последовательно. Актуальный seeder совместим с новым auth schema; ни один synthetic account не enrolled в MFA (QA runner разрешает enrollment), factor telemetry выключена. SQL history/chat-list не изменился с 1.1.4, но auth и масштаб/планы отличаются; сравнение с #51 на 10k описательное, не causal speedup. Использована существующая изолированная QA venv с vetted PyOTP 2.12.5, ничего глобально не устанавливалось.

```bash
# Согласовать локальный слот и ресурсы, один disposable run за раз.
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 100000 --pg-chats 100 --pg-samples 10 \
  --pg-distribution skewed --pg-query-study
# Только после успешного меньшего прогона и проверки свободных ресурсов:
.venv-local-qa/bin/python -m tests.local.runner postgres-baseline \
  --seed 48 --pg-messages 500000 --pg-chats 100 --pg-samples 10 \
  --pg-distribution skewed
```

Фактические прогоны использовали тот же QA stack/guard и отдельный bounded wrapper с существующим resource sampler. Перед стартом 12 CPU, ~21 GiB available RAM и ~162 GiB disk; start guard RAM≥8 GiB, disk≥30 GiB, load1≤6. Остановка своих процессов при RAM<4 GiB, disk<20 GiB, дополнительном swap>2 GiB, load1>10 три последовательные проверки или бюджете 12/15 min для 100k/500k; проверки состояния каждые ~5 s. Пределы не достигнуты, все временные сервисы/контейнеры/тома очищены. 500k намеренно **без** forced query-study (guard ≤100k). Ни одного реального сообщения/медиа, VPS или 100 VU, никаких schema/index/product changes.

| Наблюдение | 100k/100 skewed | 500k/100 skewed |
|---|---:|---:|
| Сообщений на чат min–max (synthetic) | 510–49,510 | 2,530–249,510 |
| Churn изменённых/soft-deleted | 15,421 | 76,827 |
| Полный baseline elapsed после старта стека | 36.702 s | 60.007 s |
| Whitelist table/index total до→после churn (MB decimal) | 53.55→66.62 | 258.94→326.31 |
| Cumulative WAL bytes в конце (MB decimal) | 134.11 | 809.91 |
| Sampled peak PostgreSQL container memory | 131.1 MiB | 211.4 MiB |
| Sampled peak Redis/container / API process RSS / probe RSS | 5.80 / 149.03 / 115.85 MiB | 6.03 / 148.36 / 117.33 MiB |
| Host min available RAM / disk; max load1 | 20.76 / 161.69 GiB; 0.56 | 20.70 / 160.83 GiB; 1.13 |
| Peak sampled PG CPU (% одного ядра), swap delta | 77.1%, 0 | 97.4%, 0 |

Resource samples 6/9, host samples 7/12, 0 sample errors; значения — наблюдаемые samples, не точный high-water. Whitelist relations не весь размер DB; WAL накоплен за весь прогон, не steady-state storage. В обоих: ноль temp files/deadlocks, 8/8 HTTP ACL denials в каждой фазе, outsider global search restricted, defensive SQL denied строго 0 строк. На 100k также все query-study exact row parity и actual 403/mixed ACL passed. На 500k forced plan/403 timing study не запускался.

| Warm p95 (10 samples/phase), до→после churn, ms | 100k | 500k |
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

Actual chat-list custom plan на обоих размерах использует PK probes/latest для доступных чатов, без full scan `chat_messages`; нет новой index justification. На 100k forced generic chat-list после churn p95 145.996 ms и actual full scan 100k rows; auto оставался custom (4.177 ms), не доказано, что generic выбирается в API реальной workload; **не менять** global plan settings. Defensive history gate подтверждён: обычный denied EXPLAIN ~0.11–0.12 ms / 2 shared hits / 0 message scan loops; 100k mixed authorized→denied forced generic p95 0.328/0.330 ms, auto custom 4.117/4.407 ms; actual HTTP hot 403 p95 47.926/46.756 ms. 500k только обычный baseline, не считать forced generic проверенным на нём.

**Отдельное наблюдение масштаба, без causal conclusion для HTTP:** на 500k синтетика даёт один крайне длинный hot thread (35,644 replies против 7,072 на 100k). Actual `thread_list` plan агрегирует все replies одного root через существующий `ix_messages_chat_thread_id` + Bitmap Heap Scan; ~18k shared read blocks на 500k (это промахи PostgreSQL shared buffers, не доказательство физического disk I/O). Эндпоинты thread history/changes имеют более длинный хвост, хотя узкие SQL history page/changes page быстры. Возможны side query `thread_counts`, rendering/decrypt, план/cache, но причинность не измерена. Если это важно для реального использования, отдельный focused follow-up измерить exact count/render/query timing и realistic many-root fixture, сохранив count/ACL/changes semantics. Не менять индекс/schema/denormalized counters на основании этой выборки.

Один run на размер, n=10 nearest-rank p95 является максимумом выборки. Seed/ANALYZE уже прогревают data; true cold cache не измерялся, shared reads не равны physical reads. Fixture только synthetic groups без реальных медиа, одного hot root и почти неизменного числа memberships; это проверка поведения на объёме данных, **не** production capacity, high concurrency, throughput SLA или обещание выдержать 500k сообщений на произвольном сервере.

## 8. Повторный подсчёт replies: focused follow-up (№58, 27.12.2026)

Base `36df4cf7bcd11f989d76a6314d4bb76052d0ae8b`, кандидат меняет только `MessageService`/`MessageRenderer`, без schema/API/индексов/global settings. Native synthetic diagnosis (500k/100 skewed seed48, один hot root 35,644 живых replies, 10 прогретых запросов) локализовал повтор работы: в `get_thread` root renderer вызывает `thread_counts` (median 62.182 ms), затем сервис ещё раз (63.242 ms); в `list_threads` исходный repository count/max уже занимает 63.105 ms, рендер повторяет count 61.476 ms. Это измерение стадий, не складывать отдельные квантили. `/changes?after=0` единственный count 68.083/69.925 ms до/после churn, необходим для актуального количества replies в sync body; page SQL 0.639/0.534 ms, поэтому этот count **не** убирается. Поздняя страница без тяжёлого root быстрее. Ни кэш, ни новый counter/index не внедряются.

Кандидат передаёт готовую request-local полную anchor→count map в renderer: для `get_thread` одно чтение после страницы (root field и top-level count одинакового snapshot); для `list_threads` count из уже прочитанной страницы, без второго `thread_counts`. Absent plain root по-прежнему не имеет `thread_reply_count`, existing empty anchor имеет 0, directory исключает пустые ветки, deleted/orphan root и missing last reply/pagination/follows без изменений. ACL pre/post, viewer guard и directory membership JOIN сохранены. Конкурентный write всё ещё может изменить страницу/количество между чтениями; это не гарантия whole-page transaction snapshot. Default renderer у обычной history и `/changes` оставлен без изменений.

Native unprofiled crossover, общая disposable DB, alternating AB/BA: extreme thread p95 184.609→120.744 ms до churn, 178.922→121.718 после, list 173.712→112.220 /175.414→116.436. `/changes` after p95 130.393→135.555 (+3.96%) с выраженным порядковым эффектом около ±40 ms; не считать это causal regression/ускорением. Many-root control (1000 anchors, исследуемый root 1951 replies) не дал устойчивого HTTP tail выигрыша: thread p95 80.536→86.966 /63.771→66.639, list 77.621→78.124 /77.043→73.760. Не обещать универсального ускорения.

### Independent warmed block control

Повтор независимо на свежем guarded 500k/100 skewed seed48, один disposable PG19/Redis, два реальных workers exact A=base и B=candidate, одинаковые fixture/token; SHA256 snapshots подтвердил только два изменённых product файла, schema/deploy идентичны. В каждой фазе по endpoint persistent connection, ABBA/BAAB порядок блоков меняется по phase/endpoint, 4 warmups +16 measured samples/block, n=32 на arm/endpoint/phase. Exact parsed response-body equality во всех вызовах включая warmups и 10/10 exact v1 403 каждой фазы. Нет API profiler или параллельной нагрузки на timed series. Один подготовительный независимый fresh run успешно завершил все performance series/ACL, но отдельный concurrency fixture неправильно ожидал HTTP200 вместо документированного 204 для follow; raw series не сохранены, performance summary сохранён, incomplete concurrency proof исключён. Исправленная повторная проверка exit0.

| HTTP warm p50/p95, ms (n=32 на arm) | До churn A→B | После churn A→B |
|---|---:|---:|
| Thread | 202.676/209.899→130.688/136.668 | 184.544/203.396→122.014/128.801 |
| Thread list | 198.943/205.065→126.471/131.534 | 174.102/180.001→115.348/117.241 |
| Changes after=0 | 131.609/134.784→134.338/144.418 | 126.020/134.645→126.404/130.879 |
| Changes later | 56.097/62.512→56.113/58.965 | 78.013/83.271→79.949/85.074 |
| Timeline history | 60.162/63.798→61.655/72.003 | 72.418/78.025→72.028/76.711 |

Thread/list p95 ~35–37% меньше в тяжёлом synthetic fixture, оба measured blocks быстрее. **Контрольные unfavorable observations не скрыты:** changes before +7.1% tail, after −2.8%; timeline before +12.9% isolated tail, p50 +2.5%, after −1.7% tail. Один candidate timeline block p95 78.904, другой 65.261; base 67.003/63.798. В первом independent fresh performance run изменений controls не воспроизвели в таком размере (changes +1.4/−1.5%, history +3.9/−4.4%); thread p95 208.808→137.487/202.740→131.959, list 217.789→131.959/214.359→132.290. Native и independent измерения не показывают устойчивой attributable regression в unchanged routes, но не гарантируют отсутствие tail regression при любой нагрузке.

После timed series — отдельный small group внутри того же disposable stack: absent/zero/deleted root exact A/B, 6 новых ephemeral replies + deletes и 24 direct thread/directory reader checks concurrent scheduled, 5 overlapping observations (count 1/2/3). Во всех ответах root count равен top-level, после завершения exact A/B body, 16 removed-member/outsider denials на обоих workers. Нет forced внутреннего SQL interleaving или whole-page snapshot claim. Independent полный offline unit 210 passed +112 subtests (12 известных synthetic JWT short-key warnings), targeted 17 PASS, Ruff/diff clean; native широкий disposable suite 423 +112 и 4 targeted browser PASS (не полный релизный gate). Independent API-only использовал pinned QA Python с PyOTP2.12.5; последующий полный gate с pinned Node26. Native build использовал Node20.20.2 ниже части требований, поэтому его нельзя считать полноценным релизным frontend gate.

Final independent elapsed 145.011 s, min RAM20.76 GiB / disk152.12 GiB, max load1 4.27, swapΔ0, guards не сработали. Все сгенерированные ресурсы очищены. Только один disposable stack за раз, нет production/high VU/true cold-cache. Результат — подтверждение устранения duplicate count на extreme synthetic, **не** production SLA, не user-visible speedup для произвольных тредов и не ускорение `/changes`; кандидат допускается к полному regression gate.
