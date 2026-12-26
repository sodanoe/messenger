# Redis realtime: измерение восстановления при сбоях

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/REALTIME_RECOVERY.md) ([локально](en/REALTIME_RECOVERY.md)) · **Русский**

Задача развития после Messenger 1.0, №50; см. [исследование стека](STACK_RESEARCH_1.0.md). Цель — измерить действующую доставку и сверку, включая ACL, **до** разработки нового транспорта на Redis Streams. Не добавлять Stream, новый outbox, изменение retention, production-настройки Redis или изменения app/фронтенда в рамках baseline.

## 1. Единственная разрешённая среда

Профиль `realtime-baseline` использует [существующий local QA runner](../tests/local/README.md): новое временное исходное дерево без рабочей .env, новые PostgreSQL/Redis-контейнеры, случайные credentials, два реальных Uvicorn workers на разных loopback-портах. Проверяет guard (маркер, порты, временная директория, два container IDs, флаг runner), PG major 19 и свежую БД с единственным bootstrap-администратором перед регистрацией синтетических пользователей. Настоящие подключения к рабочему VPS/DB/Redis не предусмотрены. Внешние вебхуки выключены.

Профиль дополнительно поднимает Toxiproxy и раздельные маршруты Redis для worker1 и worker2 к **одному** новому Redis. Перед работой проверяется точная topology контроллера и receiver-маршрутов. Только именованные `redis_receiver` и `receiver_api` этой инстанции могут временно выключаться; writer1 продолжает работу. Любая ошибка восстанавливает выключенный proxy в finally; runner закрывает только созданные им процессы/контейнеры. Chromium открывает локальную production-сборку Vite, HTTP/WS проксируются на worker2; обычные внешние запросы браузера блокируются. Прямой sender API и второй WS witness используют worker1 с действующими синтетическими аккаунтами. Никаких прямых Redis PUBLISH, подделки API-ответов, подмены app кода или чтения чужих данных.

Запускать **на локальном QA-компьютере**, не на VPS, не одновременно с full/faults/load/browser-matrix; 100 VU и авария оператора не входят в этот тест. Подготовить pinned Toxiproxy/Playwright Chromium и окружение по инструкции local QA, если их ещё нет.

```bash
PYTHON=.venv-local-qa/bin/python bash tests/local/realtime_baseline_smoke.sh
.venv-local-qa/bin/python -m tests.local.runner realtime-baseline \
  --seed 50 --rt-rounds 3 --rt-healthy-samples 10
```

`--rt-rounds 1|3|5` (по столько receiver Redis gaps и browser reconnect), `--rt-healthy-samples 3|10|15`, seed от 0 до 2⁶⁴-1. Команды не вызывают общий 100VU highload. Browser build нужен один раз на прогон. Не изменять системные таймеры приложения ради ускорения теста.

## 2. Сценарии и границы доказательства

- **Healthy:** real HTTP ACK отправки на worker1, реальный DOM одного сообщения на worker2, real WS frame у второго устройства того же пользователя на worker1; наблюдаемая уникальность ID в history/DOM и bounded проверка отсутствия повторного события. Проверить четыре 403 для outsider (history, changes, thread, scoped search).
- **Redis receiver gap:** receiver остаётся подключён к браузеру, его Redis route отключается; `PUBSUB NUMSUB ws:events:v2` падает с двух до одного subscriber. Owner пишет/редактирует/реагирует/удаляет/отвечает в треде с личным упоминанием на здоровом worker1; witness видит каждый соответствующий real frame, а браузер пропускает новый. Включение того же proxy без ручного refresh или произвольного fake event, подписчики опять два; естественная сверка должна восстановить одну новую строку, актуальный edit/reaction, удаление, thread reply и mention highlight. Thread reply не должен попасть в main timeline; history/changes (включая tombstone) и mention inbox через настоящий API должны подтвердить состояние. Проверяются outsider denial и absence of duplicate rows.
- **Browser reconnect:** тот же сценарий, но выключен receiver_api (TCP/WS/HTTP браузера), Redis обоих workers остаётся доступен. Ждём фактического close, после записи и восстановления измеряем реальный reconnect/sync без принудительного online event. Из-за второго устройства presence остаётся online, поэтому не полагаться на offline queue.
- **Out-of-order:** отдельно реальный Chromium WS route сохраняет только фактический edit-frame целевой синтетической строки и выпускает его после фактического reaction-frame, дублирует один настоящий creation-frame и повторяет сохранённый creation после настоящего delete. Не генерирует payload, версию, или ACL. Это намеренный client-side reorder/dedup test, а не наблюдение естественного порядка Redis. Проверить live DOM и durable API history: правка не исчезла из-за новой reaction, дважды полученный creation не удвоился, stale creation не воскресил tombstone.
- **Membership revoked during gap:** actor удаляет synthetic member из группы пока receiver Redis отрезан; здоровый worker получает member_removed, после удаления actor отправляет ещё одно synthetic сообщение. Удалённый member не должен получить новый frame/DOM, а после восстановления его ранее локально отображаемая история и sidebar должны очиститься естественной сверкой. Старое отображение во время недоступности транспорта не равнозначно новой утечке; время очистки измеряется от restore. Проверить 403 через оба workers и outsider. Отрицательная проверка отсутствия frame ограничена по времени; это не вечное доказательство отсутствия всех утечек.
- **Session revoked during gap:** отдельный synthetic login (victim) подключён raw WS к worker2, а другая действительная сессия этого же synthetic пользователя отзывает конкретную сессию через worker1, пока receiver subscriber отрезан. Проверить 401 для HTTP/WS-ticket уже на здоровом worker. Восстановить transport и дождаться двух subscribers, затем выполнить реальную новую запись; **пассивный** raw socket отозванной сессии не должен получить пост-revoke frame. Проверить API 401 через receiver; затем отдельный явный heartbeat проверяет закрытие сокета. Не путать вызванный тестом heartbeat с естественной heartbeat latency. Этот regression должен выявлять пропущенный control event, а не доказывать проблему заранее; если некорректность подтвердится, отдельно записать минимальный synthetic evidence и задать focused fail-closed fix. Не маскировать false отрицательной проверкой, не чинить product code этим harness.

Каждый сценарий имеет bounded timeouts. Синтетические аккаунты/группы отдельны, чтобы не смешивать кэш и rate limits. В rounds фиксированная маленькая нагрузка, seed управляет client IDs; случайные credentials, timestamps и порядок scheduling не обязаны побайтно совпасть. Ошибка UI/ACL/доставки — correctness failure и ненулевой exit, даже если остальные сценарии прошли. Failure report содержит только метку/тип ошибки, без сырого исключения, токена или frame. Performance threshold отдельно описывается в report и не подменяет correctness. No retries conceal failure.

## 3. Метрики и критерий решения

`realtime-baseline.json` в отдельном `.qa-results/run-*` содержит seed, количество samples, PG version, по каждому сценарию статусы, количество проверок и простые доказательства, миллисекунды и nearest-rank p50/p95/min/max. В healthy измеряем request-start→observed DOM и HTTP-success-ACK→observed DOM. Точный SQL commit timestamp не наблюдаем: commit был между началом запроса и HTTP ACK, а DOM наблюдаем с небольшой polling/control overhead. Во время gap ACK→visible включает намеренный outage; решающее сравнение — от подтверждённого включения **того же proxy** до наблюдаемого нового сообщения и полной сверки UI. Для revoke — restore→cache clear. Для искусственного reordering — отдельно latency позднего изменения после ack реакции. Не сравнивать эти разные величины.

**Цель исследования:** recovery p95 до полностью правильного UI ≤3000 ms после восстановления транспорта при одинаковой нагрузке. Это условная граница для baseline, не SLA production. 1/3/5 fault rounds — малая выборка без статистической гарантии; повторять независимые прогоны на одинаковом компьютере/seed при необходимости и не выдавать max малого набора за стабильный p95. Если p95 уже проходит и ACL/loss/dup проверены — Stream не нужен. Если не проходит, определить причину: текущий Redis reconnect/backoff, браузерный reconnect и план сверки, API latency, render, или действительная потеря live-событий. Сначала точечно улучшить существующий механизм/безопасность и повторить **тот же** тест; durable invalidation pilot только при измеримом дополнительном выигрыше после проверки необходимости. Новый транспорт сам по себе не лечит потерянный revoke и не заменяет проверку сессии.

Report whitelist фиксированных labels/чисел/булевых проверок; без usernames, chat/message IDs, URL, DSN, tokens, raw HTTP/body/frame, content, DOM dumps, browser screenshots. Обычные журналы runner могут содержать сгенерированные test credentials и WS ticket path; не публиковать их. Внешняя коммуникация/файлы только из отдельно проверенного redacted report. Не использовать этот тест как автоматический production smoke.

## 4. Первый локальный smoke (27.12.2026)

Base `afaf4cf`, синтетический fixture, PostgreSQL version_num `190000`, два worker, seed 50, 1 round / 3 healthy, Chromium на локальном QA-компьютере. Стек и frontend сборка прошли; все созданные контейнеры и тома удалены после прогона. Пять сценариев PASS, один RED, общий exit 1.

| Проверка | Наблюдение | Результат |
|---|---:|---|
| Healthy, ACK→DOM | p50 7.101 ms; p95 8.226 ms (n=3) | PASS, 3 cross-worker доставки, 4 ACL denial |
| Redis receiver gap, restore→converged | 4912.684 ms (n=1) | PASS correctness, цель 3000 ms не достигнута |
| Browser reconnect, restore→converged | 852.740 ms (n=1) | PASS correctness, цель достигнута |
| Искусственный reorder, ACK→converged | 27.085 ms (n=1) | PASS dedup, ordering, tombstone |
| Membership revoke, restore→clear | 4300.750 ms (n=1) | PASS, 12 ACL denial, новых сообщений не наблюдалось |
| Session revoke, negative regression | Проверка отсутствия нового frame не прошла; HTTP/ticket denial 3/3 | RED, отдельный security fix обязателен |

Это не результаты для production, не полноценное нагрузочное исследование и не стабильный p95. Приоритет — fail-closed regression по session revocation и повтор того же baseline после исправления; затем 3/5 fault rounds и анализ backoff/sync для Redis. Streams пока не внедрять. Не публиковать raw logs или утверждать применимость к реальным инсталляциям без проверки.

### Повтор после точечного security fix (27.12.2026)

Тот же smoke с новым egress check дал 6/6 PASS, включая отрицательную проверку session revoke: нового кадра нет, HTTP/ticket denial 3/3. Затем на том же local synthetic fixture seed 50, 3 rounds / 10 healthy, расширенная проверка 7/7 PASS:

| Проверка | Наблюдение |
|---|---:|
| Healthy, ACK→DOM | p50 10.066 ms; p95 12.903 ms (n=10) |
| Redis receiver gap, restore→converged | p50 4911.775 ms; p95 4920.766 ms (n=3) |
| Browser reconnect, restore→converged | p50 846.215 ms; p95 851.449 ms (n=3) |
| Полная недоступность Redis для receiver worker | естественное закрытие установленного WS; новых кадров/DOM во время outage нет; restore→converged 1361.673 ms (n=1), все 5 изменений восстановлены |
| Session revoke, negative regression | PASS: не было нового кадра, сокет закрылся до проверочного ping (code 1000), HTTP/ticket denial 3/3 |

Точечная проверка действующей сессии перед отправкой WS не требует нового транспорта. На каждый socket/event — один дополнительный Redis MGET (два ключа); максимум 32 одновременных egress-проверки/worker, суммарный timeout 3 s, без positive cache и блокировки менеджера на network wait. При отсутствии authoritative Redis доставка закрывается fail-closed; committed state восстанавливается sync. Запись уже допущенного in-flight сообщения не является атомарной транзакцией с отзывом сессии. Без production/100 VU заявлений.

Отдельный targeted auth/WS/faults suite 26/26, включая 12 настоящих получателей на двух workers и 5 commits: 60/60 frames, request→WS p95 41.683 ms, ACK→WS p95 15.414 ms (обрезано до 0, если доставка раньше ACK). Небольшие выборки healthy до/после не устанавливают статистически overhead; нагрузочный эксперимент отдельно при необходимости. Redis recovery стабильно около 4.9 s (цель 3 s не достигнута), значит отдельно проверить existing reconnect/backoff, без внедрения Streams на основании этой выборки.

### A/B короткого Redis gap (№55, 27.12.2026)

Сравнение на одном local QA-компьютере: база `ec186be` (только диагностическая инструментализация) и кандидат с изменением backoff одного Pub/Sub listener. Три независимые пары свежих disposable стеков последовательно: seed 55 база→кандидат, seed 56 кандидат→база, seed 57 база→кандидат. В каждом run 3 fault rounds / 10 healthy, всего 9 коротких gap / 30 healthy на arm. Все шесть run 7/7 PASS (42 сценария), в том числе ACL/session revoke, committed sync/delete/thread/mention, отсутствие loss/duplicate, восстановление после длительной недоступности Redis. Независимый наблюдатель опрашивает NUMSUB каждые ~50 ms через здоровый Redis route, поэтому это наблюдение восстановления счётчика подписчиков, не точное время resync hint.

| Наблюдение | База | Кандидат |
|---|---:|---:|
| Короткий Redis gap, restore→fully converged p50 / p95 (n=9) | 4913.096 / 4921.690 ms | 936.765 / 1049.977 ms |
| Restore→NUMSUB=2 p95 (n=9) | 4566.485 ms | 762.628 ms |
| NUMSUB=2→fully converged p95 (n=9) | 455.852 ms | 395.304 ms |
| Healthy, ACK→DOM per-run p95 (3×10) | 12.630, 11.911, 12.459 ms | 11.903, 11.988, 13.274 ms |
| Browser reconnect, restore→converged p95 (n=9) | 855.049 ms | 846.989 ms |
| Длительная недоступность Redis, restore→converged p95 (n=3) | 1359.301 ms | 1363.825 ms |
| Membership revoke, restore→clear p95 (n=3) | 4303.147 ms | 181.100 ms |

Короткая пауза оказывается преимущественно временем повторной подписки, а не frontend reconcile. Per-run p95 короткого gap для каждого из seed 55/56/57: база 4913.096/4921.690/4914.798 ms, кандидат 1049.977/948.156/943.334 ms. Кандидат заменяет фиксированное ожидание 5 s после ошибки Pub/Sub на базу 1, 2, 4, 5 s, случайную добавку до 0.25 s с жёстким максимумом 5 s; сброс только после реального `SUBSCRIBE` ack. Минимум 1 s сохраняет bounded retry, длительный outage не ускоряет предельную частоту retry. `aclose()` Redis client 8.2.1 разрывает соединение и освобождает его в пуле; лишний `UNSUBSCRIBE` на сломанном транспорте мог инициировать reconnect и пропустить cleanup при ошибке. По всем трём полным fault suites transport предупреждения receiver worker 27→33, кандидат base 1 s ×18, 2 s ×3, 4 s ×3, 5 s ×9; здоровый worker 0→0, listener crashes 0→0. Это число наблюдавшихся failures/retry, не CPU benchmark. Unit 132 passed +111 subtests; проверены последовательность/предел backoff, reset по ack, отмена/cleanup, egress security.

Цель ≤3 s достигнута во всех девяти коротких gap (примерно 4.69× по наблюдаемому p95), но n=9 nearest-rank p95 является максимумом выборки, не production SLA. Healthy выводим per-run p95: исходный отчёт хранит агрегаты, а не 30 raw latencies, поэтому pooled p95 не вычисляем из этих трёх p95. При длительном outage NUMSUB может восстановиться позднее браузерной HTTP-сверки (seed 55: 3603.145 ms после restore у кандидата, DOM 1355.645 ms), поэтому clamp остатка до 0 и не считать это точным временем resync. При достижении 5 s cap произвольный момент восстановления всё ещё может ожидать до 5 s. Streams, WebSocket auth, membership routing и frontend sync не менялись; production load/данные не измерялись.

## 5. Что не измеряется

Общая недоступность Redis/PostgreSQL fail-closed и lost HTTP response проверяются существующим `faults` (`tests/local/test_faults.py`), reconnect hint — `tests/unit/test_resubscribe.py`, out-of-order state unit — `tests/client/realtime.test.mjs`. Новый baseline не заменяет эти тесты или полный браузерный/regression gate. Не моделирует kill API между SQL commit/publish, аварийное отключение питания/AOF loss, кластер Redis, 100 VU, длительную offline retention, physical phones и реальные данные. Не заявлять exactly-once transport: duplicate delivery допустима, потеря committed актуального состояния/двойной UI-эффект/доступ после revocation — нет.

Официальные источники: [Redis Pub/Sub delivery semantics](https://redis.io/docs/latest/develop/pubsub/), [Redis Streams idempotency](https://redis.io/docs/latest/develop/data-types/streams/idempotency/), [Playwright WebSocketRoute](https://playwright.dev/python/docs/api/class-websocketroute). Подробные причины отказа от wholesale миграции: [stack research](STACK_RESEARCH_1.0.md).
