# Тестирование

## 1. Подход

Тесты — преимущественно интеграционные: они ходят по HTTP к работающему API, создают пользователей через публичные endpoints и проверяют поведение системы целиком. Часть тестов импортирует серверный код напрямую (жизненный цикл файлов, переподписка), поэтому для них нужны `sqlalchemy` и `pydantic_settings` в окружении pytest.

Тесты **создают и удаляют данные**, меняют счётчики входа и пишут медиа. Запускайте их только на отдельном тестовом стенде. Никогда — на production.

## 2. Изолированный стенд

Нужны отдельные:

- PostgreSQL 16 с пустой базой;
- Redis 7;
- каталог `MEDIA_DIR`;
- запущенный API на `BASE_URL`.

Типовой запуск:

```bash
# 1. Отдельная БД и Redis (например, через docker-compose с другими портами)
# 2. .env для тестового стенда: DATABASE_URL, REDIS_URL, MEDIA_DIR, JWT_SECRET, CRYPTO_KEY
# 3. Bootstrap
python -m app.scripts.bootstrap_db

# 4. API
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Администратор стенда создаётся bootstrap-скриптом. Его пароль передаётся в тесты через `ADMIN_PASSWORD`.

## 3. Запуск

```bash
source .venv/bin/activate
python -m pip install -r requirements-test.txt

export BASE_URL=http://127.0.0.1:8000
export REDIS_URL=redis://127.0.0.1:6379/0
read -rsp 'Пароль администратора тестового стенда ' ADMIN_PASSWORD
export ADMIN_PASSWORD

python -m pytest -q tests
```

Дополнительно:

```bash
# Node-тесты клиента (Node.js 24)
node --experimental-vm-modules --test tests/review-client.test.mjs

# Frontend
cd frontend
npm run lint
npm run build
```

### Два процесса API

Для проверки multi-worker доставки запустите второй Uvicorn на тех же БД и Redis:

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

И укажите:

```bash
export SECOND_BASE_URL=http://127.0.0.1:8001
```

Без `SECOND_BASE_URL` один интеграционный тест будет пропущен.

## 4. Наборы тестов

| Файл | Что проверяет |
|---|---|
| `test_auth.py` | Вход, регистрация, инвайты, `/users/me` |
| `test_auth_extended.py` | Refresh, logout, смена пароля, границы токенов |
| `test_business_logic.py` | Сценарии контактов, чатов и сообщений |
| `test_chats.py` | Личные и групповые чаты, список, участники |
| `test_cleanup.py` | Удаление учётной записи и связанных данных |
| `test_runtime_guards.py` | Квоты, файлы, ключ, HTTP-пробы, Redis и проверка webhook. Локальный запуск через `python -m unittest tests.test_runtime_guards` |
| `test_contacts.py` | Контакты, личный список блокировок, поиск |
| `test_direct_visibility.py` | Закрытие диалога, ACL, история и повторное открытие |
| `test_user_directory.py` | Каталог: приватность, пагинация и отсутствие побочных эффектов |
| `test_delivery_v2.py`, `test_delivery_v3.py` | Идемпотентность, версии доставки, `/changes`, два процесса |
| `test_emoji.py` | Кастомные стикеры, uploader/admin ACL, REST/WS реакции |
| `test_security_boundaries.py`, `test_security_headers.py`, `test_rate_limit.py`, `test_jwt_compat.py` | Границы ID, токены, заголовки, атомарные лимиты, реакции |
| `test_attachments.py`, `test_channels.py`, `test_threads.py`, `test_mentions.py`, `test_search.py` | Вложения, ACL каналов, треды, упоминания, bounded поиск |
| `test_file_lifecycle.py` | Жизненный цикл файлов (импорт серверного кода) |
| `test_integrity.py` | Целостность связей и ограничения |
| `test_media.py` | Загрузка и доступ к медиа |
| `test_messages.py` | История, отправка, edit/delete, реакции |
| `test_orphan_media.py` | Аудит осиротевших файлов |
| `test_presence_receipts.py` | Presence и квитанции прочтения |
| `test_resource_health.py` | Отсутствие busy-loop в фоновых задачах |
| `test_resubscribe.py` | Переподписка Pub/Sub |
| `test_review_regressions.py` | Приёмочные регрессии API |
| `test_security.py` | Авторизация, path traversal, границы доступа |
| `test_ws.py` | WebSocket-тикет и подключение |

`tests/conftest.py` предоставляет:

- `client` — httpx-клиент с `BASE_URL`;
- `admin_token` — вход администратором;
- `make_user` — фабрику пользователей (инвайт + регистрация) с удалением через `DELETE /users/me`;
- `redis_client` — прямое подключение к Redis для очистки служебных ключей; тест пропускается, если Redis недоступен.

## 5. Браузерные сценарии

Требуются работающие API и Vite, а также Playwright:

```bash
python -m pip install playwright
python -m playwright install chromium
```

Smoke-сценарий:

```bash
WEB_URL=http://127.0.0.1:5173 python tests/browser_smoke.py
unset ADMIN_PASSWORD
```

Интерфейсный сценарий (прочтение, статусы, поиск, галерея, язык):

```bash
WEB_URL=http://127.0.0.1:5173 python -m tests.browser_interface
```

Большая история (виртуализация на 1000 сообщений и восстановление после разрыва WS):

```bash
WEB_URL=http://127.0.0.1:5173 python -m tests.browser_long_history
```

Для двух последних нужен `ADMIN_PASSWORD`. Запускайте сценарии по отдельности: серия входов может упереться в минутный rate limit. После серии входов дождитесь сброса ограничения.

## 6. Как добавлять тесты

- Используйте `make_user` и публичные API, а не прямые вставки в БД, если проверяется поведение системы.
- Для каждого теста создавайте свои чаты/контакты и удаляйте их в `finally`.
- Не полагайтесь на порядок тестов: фикстуры создают уникальные имена.
- Для проверки двух процессов используйте `SECOND_BASE_URL` и помечайте тест пропуском, если он не задан.
- Для Regressions сначала воспроизведите баг на минимальном сценарии, затем добавьте тест в `test_review_regressions.py`.
- Не ослабляйте существующие проверки ради зелёного CI.

## 7. CI

В репозитории нет готового CI-конфига. Рекомендуемый pipeline:

1. `pip install -r requirements-test.txt`.
2. Поднять PostgreSQL 16 и Redis 7 в service containers.
3. Bootstrap + запуск API.
4. `pytest -q tests`.
5. `cd frontend && npm ci --legacy-peer-deps && npm run lint && npm run build`.
6. Node-тесты на Node.js 24.

Покрытие (coverage) в репозитории не собирается. Если добавляете `pytest-cov`, исключайте `tests/` и миграции.

## 8. Ограничения

- Тесты требуют живого стенда и не запускаются в одном процессе с приложением.
- Часть проверок зависит от состояния Redis (presence, rate limit, offline-inbox) и может быть flaky при совместном стенде.
- Браузерные сценарии не запускаются в CI без Playwright-браузера.
- Нет нагрузочных тестов; производительность истории и WebSocket проверяется точечно.

## Self-hosted smoke

`bash tests/install_smoke.sh` проверяет реальный отдельный стек Docker Compose v2 с пустой БД из заранее подготовленных образов (`--offline`), локальные Swagger/ReDoc, затем повторную установку с сохранением ключей, аккаунта и истории. Требуются Docker, Compose v2, Python 3 с `websockets>=13` (только для smoke-теста, `PYTHON=.venv/bin/python` при использовании venv), curl и openssl. Тест использует случайный проект и доступный localhost-порт; рабочие тома не затрагиваются.

`PYTHON=.venv/bin/python bash tests/backup_restore_smoke.sh` проверяет согласованный бэкап и восстановление в два отдельных временных Docker-проекта: расшифрованная история, исходное изображение (SHA-256), обычный файл в треде, упоминание, поиск, права владельца стикера, статус профиля, настройки медиа, недействительность старой сессии в восстановленном стеке, отказ при существующем проекте и повреждённой копии, а также обновление текущей схемы с бэкапом. Установите требования из `requirements-test.txt` для Python smoke-теста.

`BASE_URL=http://127.0.0.1:8080/api/v1 WEB_URL=http://127.0.0.1:8080 CHROMIUM_PATH=/path/to/chrome python -m tests.browser_channels` — браузерная проверка каналов на изолированном стенде (Playwright): создать публичный и приватный, вступить, получить сообщение по WebSocket, пригласить участника, передать владение и выйти. Проверяет, что скрытый приватный канал не виден в каталоге постороннему. Требуется тестовый `ADMIN_PASSWORD`.

`BASE_URL=http://127.0.0.1:8080/api/v1 WEB_URL=http://127.0.0.1:8080 CHROMIUM_PATH=/path/to/chrome python -m tests.browser_threads` — два тестовых клиента, изоляция главной ленты, черновик, WebSocket, приватное изображение, доступ к треду после удаления корня. `tests/test_threads.py` проверяет ACL, пагинацию, повтор запроса, счётчик через `/changes`, удаление автора и кадры WebSocket.

`BASE_URL=http://127.0.0.1:8080/api/v1 WEB_URL=http://127.0.0.1:8080 CHROMIUM_PATH=/path/to/chrome python -m tests.browser_mentions` — подсказки `@` в чате и треде, подсветка, личный inbox и переход к старому сообщению за пределами первой страницы. Backend `tests/test_mentions.py` проверяет парсер, ACL, переименование, удаление и новые упоминания при редактировании.


Браузерные проверки 0.9: `python -m tests.browser_refactor` (desktop/mobile редактирование, профиль, поиск и навигация), `python -m tests.browser_performance` (100 разных изображений и количество запросов треда), `python -m tests.browser_search`, `python -m tests.browser_attachments`, `python -m tests.browser_emoji_acl`. Все требуют отдельного тестового проекта и локальные BASE_URL, WEB_URL, ADMIN_PASSWORD; не запускайте на рабочем сервере.

Физическое удаление после последней ссылки проверяет `tests/attachment_lifecycle_smoke.py` внутри одноразового API-контейнера (см. заголовок скрипта). `tests/quota_smoke.py` запускается только на loopback-стенде с MEDIA_STORAGE_LIMIT_MB=2, MEDIA_USER_LIMIT_MB=1 и MESSENGER_QUOTA_SMOKE=1. Он проверяет общий и персональный лимиты, в том числе аватары и освобождение квоты при удалении.
