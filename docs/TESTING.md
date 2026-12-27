# Тестирование

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/TESTING.md) ([локально](en/TESTING.md)) · **Русский**

Тесты создают и удаляют данные, изменяют счётчики входа и пишут медиа. **Запускайте интеграционные и браузерные проверки только на отдельном тестовом стенде, никогда на production.** Unit и Node-проверки работают без живого API.

## Локальная лаборатория и CI

Тяжёлые проверки хранятся в [tests/local](../tests/local/README.md), нагрузка — в `tests/local/highload/`. Обычный серверный `pytest tests/` их не собирает и не устанавливает их зависимости. Runner поднимает только одноразовые PostgreSQL/Redis, два API-процесса на случайных loopback-портах, временные ключи и медиа; проверяет маркер стенда, не читает рабочий `.env` и удаляет только собственные ресурсы.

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

Профиль `realtime-baseline` отдельно измеряет восстановление UI при Redis/network gap с двумя workers, actual frame reorder и ACL; [runbook](REALTIME_RECOVERY.md).

Отдельный профиль `postgres-baseline` только на локальном стенде измеряет реальные SQL/HTTP read-paths, ACL и контролируемый churn; см. [runbook диагностики PostgreSQL](POSTGRES_DIAGNOSTICS.md). Не запускать одновременно с другими тяжёлыми профилями.

GitHub Actions `QA` использует переносимый профиль `fast` на push/PR с read-only checkout, без серверных токенов. Схема, явная классификация ACL, stateful, Toxiproxy, k6, coverage, WebKit/Firefox/axe, сканеры, реальный upgrade со старого коммита и точечный mutmut запускаются отдельными профилями; подробности, установка pinned инструментов и отчёты в `.qa-results/` — в [локальной инструкции](../tests/local/README.md). Нагрузку запускайте отдельно от других тяжёлых проверок. Порог — baseline для локальной машины, не SLA production.

### Rich-v1: раздельные ON/OFF gates (schema48)

По умолчанию для установки rich writes OFF. Изолированный runner явно включает ON для Python `fast`/`extended` (и обычных rich backend проверок), чтобы не скрыть неработающие routes; `browser` сначала выполняет полный Python с ON, затем перезапускает **два собственных** API workers OFF для прежнего Markdown browser `--suite all`; `browser-matrix` OFF. Новые профили `rich-browser` ON (`--suite rich`) и `rich-browser-matrix` ON (`QA_RICH_MATRIX=1`, pinned axe-core/библиотеки) отдельно проверяют настоящий клиент. Перед browser runner проверяет значение у **обоих живых** API через `/capabilities`, а не только requested env. Не выставлять production флаг ради QA.

```bash
# pinned локальное окружение и Node26, один disposable profile за раз
.venv-local-qa/bin/python -m tests.local.runner fast
.venv-local-qa/bin/python -m tests.local.runner extended --seed 60
.venv-local-qa/bin/python -m tests.local.runner browser
.venv-local-qa/bin/python -m tests.local.runner browser-matrix
.venv-local-qa/bin/python -m tests.local.runner rich-browser
.venv-local-qa/bin/python -m tests.local.runner rich-browser-matrix
```

Gate rich-v1: shared golden `tests/fixtures/rich_v1.json` (15 valid/34 invalid) canonical/Unicode/bounds/URL/projection/mentions, raw duplicate/size/depth; key/AAD/tamper/swap/projection mismatch/CAS; actual API/WS rich direct/group/thread, style-only/retry/stale/revoke, old routes 409, OFF read/ON/OFF gates, reply/mentions/search/webhook/bot/attachment ACL, pagination/cursors/deleted/tombstones/reordered events and bounded replay/fanout. Проверить populated47→48 exact old bytes, старый binary отказ, downgrade/trigger, fresh bootstrap и matching key restore. UI отдельно: actual Chromium/Firefox/WebKit/mobile emulation, caret/selection/IME/undo/style-only edit/list/code/paste/retry/drafts/attachment/thread/keyboard/axe; physical iOS/Android и реальная UX — отдельный пилот. Full regression, backup/restore и operator deployment/activation gate mandatory, browser matrix не заменяет physical device или полный restore.

Backend-only synthetic evidence (до общего релизного gate): frozen backend 309 unit +112 subtests, 77 real message integration, 6 focused rich/upgrade/flag tests, 3 resource/replay/integrity; populated47→48 old bytes unchanged, true old startup refusal, downgrade/partial update refusal, ON/OFF read retained. Реальный отдельный PostgreSQL logical `pg_dump`→`pg_restore` проверил exact projection/doc ciphertext, trigger/revision, full preflight и wrong-key refusal, **не** полный selfhost/media backup/restore. Resource fixture: 210 rich docs (191,082 canonical bytes и 256 resolved mentions каждый), полная pagination 100 roots/replies, history/changes/long thread, 20 legacy roots/40 MD messages unchanged; 6 concurrent reads на двух API workers 3.129s total, max response 1,794,555 bytes, simultaneous workers RSS peak 355,636 KiB (~347 MiB combined, не whole-stack). Это маленькая local synthetic проверка bounds/ACL, не production throughput/SLA. На момент этой записи combined real browser/full selfhost/physical restore и production ещё не подтверждены.

## Структура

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

Unit-тесты проверяют в том числе OpenAPI v1 и legacy-контракт, безопасные ошибки, локальную документацию, крипто- и JWT-совместимость, обработку вложений, парсер упоминаний, поиск, безопасность бэкапов, заголовки и файловый lifecycle. Интеграционные проверки используют публичный API, а не внутренние функции.

## Запуск Python

Из корня репозитория:

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q tests/unit
```

Unit используют безопасные локальные значения по умолчанию вместо чтения рабочего `.env`; отдельный сервер им не нужен. При запуске полного набора изолированный тестовый стенд задаёт собственные значения переменных окружения.

Для интеграции поднимите **отдельные** PostgreSQL 19.0, Redis 8.12.2 на свободных портах, API и временный каталог `MEDIA_DIR`. Укажите тестовые `DATABASE_URL`, `REDIS_URL`, `MEDIA_DIR`, `JWT_SECRET`, `CRYPTO_KEY` и пароль тестового администратора. Инициализируйте пустую БД через `python -m app.scripts.bootstrap_db`, затем запустите Uvicorn. Для проверки межпроцессных сценариев поднимите второй API с той же тестовой БД и Redis.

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

Тесты с обязательным вторым процессом укажут на отсутствие `SECOND_BASE_URL`. Для полного QA он необходим; второй API должен работать с тестовой, а не рабочей БД. При отсутствии `BASE_URL` интеграционные HTTP-фикстуры останавливаются; Redis-проверки требуют явно заданного и доступного `REDIS_URL`, а не молча пропускают проверку.

`tests/integration/conftest.py` предоставляет `client`, `admin_token`, `make_user`, `redis_client`. Общие `auth`, `get_chat`, `create_channel`, `send_message` находятся в `tests/support/api.py`; изображения и WS — в `support/media.py` и `support/realtime.py`. Очистка лимита входа затрагивает только уникальные аккаунты самого теста.

## Воспроизводимая случайность и повторы

При каждом Python QA выбирается случайный seed, который печатается в заголовке и итогах. Проверенные независимые unit-наборы и отдельные интеграционные файлы перемешиваются; проверки лимитов, гонок, производительности и остальные сценарии сохраняют порядок. Фикстура `qa_rng` создаёт стабильный поток для каждого node ID, независимо от порядка/повторов. Генерируем Unicode, имена вложений, размеры, настройки лимитов, ID, даты и варианты сообщений; фиксированные regression cases остаются.

```bash
python -m pytest -q tests --qa-seed=312
MESSENGER_QA_SEED=312 python -m pytest -q tests/unit
python -m pytest -q tests --qa-seed=312 --qa-no-shuffle --qa-no-retry
```

Только на явном одноразовом loopback API/Redis с нестандартными портами разрешены до двух дополнительных попыток для выбранных тестов со свежими аккаунтами. Повторяется весь тест с function-scoped фикстурами, а не HTTP POST. Условие: настоящий `httpx.ConnectTimeout` или `httpx.ReadTimeout` при setup/call и успешный teardown. Ошибки assertions, HTTP-ответы, безопасность, ошибки очистки и исчерпанные попытки остаются провалом QA; каждый повтор отражается как RERUN. Не используйте интеграцию на production. Список карантинных по транспорту сценариев и перемешиваемых модулей находится в `tests/support/qa.py`.

## Клиентские тесты

Node.js 24, без сети и браузера:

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

В 0.9.48 сохранены 18 клиентских наборов: `auth`, `realtime`, `composer`, `media`, `conversations`, `threads`, `presentation`, `build_update`, `chat_files`, `draft_storage`, `message_permalink`, `notification_preferences`, `notification_target`, `pinned_messages`, `presence`, `saved_messages`, `search_filters`, `viewport`. Актуальный список — файлы `tests/client/*.test.mjs`. `support.mjs` создаёт новый изолированный VM и мок приложения для каждого теста.

## Браузерные проверки

Требуются тестовые API, фронтенд (Vite preview или отдельный локальный стенд), Playwright и Chromium:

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

- **Smoke:** длинная лента, явное прочтение, потерянный ответ, черновики и повтор отправки.
- **Regression:** интерфейс desktop/mobile, каналы, приватность, блокировки, роли, архив, избранное, непрочитанные, треды, упоминания, поиск, файлы и эмодзи, рабочая лента и цветовые темы; черновики, версия и безопасное обновление, отложенные чанки и их отказ, админка и сеансы, боты и вебхуки, пагинация и лимиты. Полный список формируется из `tests/browser/__main__.py` и сверяется с файловой структурой.
- **Performance:** длинная история с 1000 сообщений и восстановлением после разрыва WS; изображения, запросы и рендер большого треда.

Runner запускает каждый сценарий в отдельном процессе и проверяет, что все сценарии входят в `all` ровно один раз. Общие входы, генерация тестовых пользователей, изображения и очистка находятся в `tests/browser/support.py`. При серии входов учитывайте серверный rate limit. Для **собственного одноразового loopback-стенда** с отдельными нестандартными портами API, WEB и Redis можно использовать `--reset-isolated-login-counters`: сбрасываются только известные тестовые ключи администратора и loopback-IP; по умолчанию никакой такой очистки нет.

## Эксплуатационные smoke-сценарии

```bash
PYTHON=.venv/bin/python bash tests/ops/install_smoke.sh
PYTHON=.venv/bin/python bash tests/ops/backup_restore_smoke.sh
```

Сценарии создают случайные Docker Compose-проекты с отдельными томами, портами и ключами. Первый проверяет пустую и повторную offline-установку, Swagger/ReDoc, защитные заголовки SPA, immutable JS, no-store version.json, 404 отсутствующего чанка, сохранность ключа и истории. Второй — backup/restore, расшифрованные сообщения, изображения, файлы, треды, поиск, роли, медиа, недействительность старой сессии и машинных ключей, отмену скопированной очереди исходящих вебхуков, безопасный отказ при повреждённой копии и сохранность исходного стека при обычном обновлении. В 0.9.48 реальный изолированный backup/restore/update также завершился успешно (code 0): подтверждён SHA-256 дайджест в БД, истёкший код отклонён, исходный стек при штатном обновлении сохранил 4 действительных личных кода, восстановленная копия содержала 0 кодов и отклонила старый код. Все временные ресурсы удалены.

`tests/ops/attachment_lifecycle_smoke.py` проверяет фактическое удаление файлов внутри одноразового API-контейнера (см. заголовок скрипта). `tests/ops/quota_smoke.py` требует loopback-стенд с MEDIA_STORAGE_LIMIT_MB=2, MEDIA_USER_LIMIT_MB=1 и MESSENGER_QUOTA_SMOKE=1.

## Добавление проверок и QA

- Выбирайте соответствующий домен, а не общий catch-all файл. Регрессионный сценарий должен воспроизводить проблему и проверять минимальный ожидаемый результат.
- Используйте общие helpers и фикстуры; не импортируйте соседние файлы тестов.
- Создавайте уникальных пользователей/чаты; чистите собственные ресурсы в `finally`, не полагайтесь на порядок выполнения.
- Для многопроцессных тестов используйте два API на одной тестовой БД/Redis.
- Не ослабляйте тесты ради зелёного CI. Фиксируйте результаты unit, integration, Node и browser по отдельности.
- Полный серверный gate остаётся `pytest -q tests`; для разработки к нему добавляются клиентская сборка, Node и браузерные сценарии. Перед публичными релизами выполняйте также эксплуатационные smoke.

На 0.9.48 локальный полный QA прошёл: **296 Python-тестов + 100 subtests, 91 Node-тест, 46 браузерных сценариев**, включая личное восстановление. Это результат одноразового локального стенда; отдельный эксплуатационный backup/restore/update 0.9.48 завершился успешно (результаты выше). На VPS тот же проверенный кандидат 7bf5db4f1354 после первого HTTPX ReadTimeout успешно прошёл повторный gate: 296 + 100 subtests без изменения теста; независимые три повторения проблемного теста на локальном изолированном стенде также успешны. Проверка не эквивалентна независимому аудиту или гарантии SLA. См. [AUDIT_1.0.md](AUDIT_1.0.md).

### Исходящие вебхуки: тест без внешней сети

Обычный набор тестов проверяет транспорт (DNS/IP/TLS/HMAC/редиректы) на моках и отключённое по умолчанию состояние API. Для полной проверки реального воркера и очереди есть отдельный тестовый ASGI wrapper `tests.support.fake_outgoing_app:app`, **не** `app.main:app`. Он принимает только явно указанный `QA_OUTGOING_MOCK=1`, единственный зарезервированный домен `OUTGOING_WEBHOOK_ALLOWED_HOSTS=hooks.example.invalid`, временный файл `QA_OUTGOING_CAPTURE` внутри /tmp и диспозабельные локальные PostgreSQL/Redis на нестандартных портах. Запустите обычную миграцию/инициализацию тестовой БД, затем uvicorn с этим wrapper и `BASE_URL` на его локальном нестандартном порту. Команда `python -m tests.support.outgoing_proof` создаёт синтетические события, проверяет сохранённый шифрованный ключ, HMAC, устойчивую очередь ID, дедупликацию, повтор 503, отсутствие бот-циклов, отзыв и каскад. Она не отправляет никаких реальных сетевых запросов получателям. Браузерный сценарий `outgoing_webhooks` с тем же QA-флагом проверяет мобильный интерфейс; без флага проверяет выключенный по умолчанию режим. Удалите временную БД, Redis и файл захвата по завершении.

### Массовая подготовка длинной истории

`long_history` создаёт 1000 синтетических сообщений на диспозабельном стенде. Чтобы не ослаблять защитный лимит production, тест сбрасывает только счётчик своего временного аккаунта каждые 200 сообщений, после проверки явно заданных нестандартных loopback-портов API/WEB/Redis. Отдельные integration-тесты проверяют фактический 429 общего счётчика и неизменность истории; browser message_rate_limit проверяет реальный 429, локализованное время ожидания и восстановление текста с успешной единственной отправкой.
