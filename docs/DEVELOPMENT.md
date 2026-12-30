# Разработка

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/DEVELOPMENT.md) ([локально](en/DEVELOPMENT.md)) · **Русский**

## 1. Требования

| Инструмент | Версия |
|---|---|
| OS | Linux или macOS |
| Python | 3.12+ |
| Node.js | 26 (версия CI и локального QA) |
| npm | из состава Node |
| Docker | Docker Engine + Compose v2 с поддержкой `--wait` |
| Порты | `5432` (PostgreSQL), `6379` (Redis), `8000` (API), `5173` (Vite) |

Для Windows используйте WSL2: `setup_local.sh` рассчитан на Bash и локальный Docker.

## 2. Быстрый старт

```bash
git clone <repo-url>
cd messenger
bash setup_local.sh
```

Скрипт:

1. Проверяет версию Python.
2. Если `.env` отсутствует, создаёт его из `.env.example`, подставляя случайные значения вместо `REPLACE_DB_PASSWORD`, `REPLACE_JWT_SECRET`, `REPLACE_CRYPTO_KEY`.
3. Создаёт `.venv`, ставит `requirements-test.txt` (включает `requirements.txt`) и скачивает закреплённые версии локальных Swagger UI и ReDoc с проверкой SHA-512. При ручном запуске выполните `python -m app.scripts.fetch_api_docs` один раз.
4. Проверяет, что `DATABASE_URL` и `REDIS_URL` указывают на localhost, а `COOKIE_SECURE=false`.
5. Запускает PostgreSQL 19.0 и Redis 8.12.2 через `docker-compose.yml`.
6. Выполняет `python -m app.scripts.bootstrap_db`.
7. Запускает Uvicorn с `--reload` на `127.0.0.1:8000`.

При первом запуске bootstrap запросит пароль администратора (от 12 символов Unicode до 72 байт UTF-8). Логин — `ADMIN_USERNAME`, по умолчанию `admin`. Для автоматизации можно передать `ADMIN_PASSWORD` через временное окружение; не сохраняйте пароль в истории shell или в файле. Для обычной установки используйте интерактивный запрос. Например, в Bash:

```bash
read -rsp "Local administrator password: " ADMIN_PASSWORD
printf '\n'
export ADMIN_PASSWORD
bash setup_local.sh
unset ADMIN_PASSWORD
```

Повторный запуск сохраняет существующий `.env`, пароль администратора и ключи.

### Уже есть PostgreSQL и Redis

```bash
cp .env.example .env
# заполните REPLACE_... и проверьте COOKIE_SECURE=false
bash setup_local.sh --existing-services
```

Скрипт не перезаписывает существующий `.env`. Используйте только свою локальную БД/Redis; loopback сам по себе не означает одноразовый стенд.

## 3. Frontend

Во втором терминале:

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

- Откройте `http://127.0.0.1:5173`.
- Vite проксирует `/api/v1` (используется текущим клиентом), а также legacy `/auth`, `/users`, `/contacts`, `/chats`, `/channels`, `/mentions`, `/search`, `/media`, `/admin`, `/emojis` и `/ws` на `http://127.0.0.1:8000`.
- Другой адрес: `VITE_PROXY_TARGET=http://127.0.0.1:8001 npm run dev`.
- `VITE_API_URL` при локальной разработке оставьте пустым: клиент использует `window.location.origin`.

Проверки:

```bash
cd frontend
npm run lint
npm run build
```

Rich-v1 — отдельный визуальный режим (ProseMirror, canonical doc из [API](API.md)), не конвертация Markdown. Общий редактор main/thread/inline edit переключается по backend `/api/v1/capabilities`; хранит rich draft/retry snapshot отдельно от прежнего строкового Markdown. Server authoritative validation/mentions/revision; shared golden fixture `tests/fixtures/rich_v1.json` для Python/JS, literal projection и режимы нагрузки/пагинации согласованы. Тестировать оба режима на disposable (`rich-browser`, `rich-browser-matrix` и старые OFF suite), не включать флаг рабочей установки для разработки; см. [TESTING](TESTING.md).

## 4. Конфигурация

`app/core/config.py` читает переменные окружения и `.env` (pydantic-settings, `extra="ignore"`). Неизвестные переменные игнорируются.

| Переменная | Обязательно | По умолчанию | Описание |
|---|---|---|---|
| `DATABASE_URL` | да | — | `postgresql+asyncpg://...` |
| `REDIS_URL` | нет | `redis://localhost:6379` | Redis |
| `JWT_SECRET` | да | — | Ключ HS256 |
| `JWT_EXPIRE_MINUTES` | нет | `15` (приложение); `60` (production Compose) | Срок access-токена |
| `COOKIE_SECURE` | нет | `true` | `false` только для локального HTTP |
| `CRYPTO_KEY` | да | — | 64 hex-символа (32 байта) |
| `ADMIN_USERNAME` | нет | `admin` | Логин основного администратора |
| `MESSAGE_WRITE_LIMIT_PER_MINUTE` | нет | `300` | Общий лимит действий с сообщениями на аккаунт в минуту (30–5000) |
| `OUTGOING_WEBHOOK_ALLOWED_HOSTS` | нет | пусто | Точные публичные HTTPS-домены через запятую, пусто отключает воркер |
| `TOTP_ENROLLMENT_ENABLED` | нет | `false` | Запрещает новое подключение MFA, не отключает проверку имеющегося фактора |
| `RICH_V1_WRITE_ENABLED` | нет | `false` | Разрешение только новых v1 rich mutations, чтение не зависит от флага |
| `MEDIA_DIR` | нет | `/app/media` | Каталог медиа; локально `./media` |
| `MEDIA_MAX_UPLOAD_MB` | нет | `20` | Лимит загрузки |
| `MEDIA_STORAGE_LIMIT_MB` | нет | `2048` | Лимит хранилища в МиБ |
| `MEDIA_USER_LIMIT_MB` | нет | `0` | Квота вложений пользователя в МиБ, 0 отключает проверку |
| `MEDIA_MIN_FREE_MB` | нет | `128` | Резерв свободного места для загрузок в МиБ |
| `MEDIA_MAX_SIZE` | нет | `1024` | Максимальная сторона, px |
| `MEDIA_COLORS` | нет | `64` | Legacy-параметр палитры; сейчас не применяется |
| `MEDIA_QUALITY` | нет | `55` | Качество JPEG |
| `MEDIA_TTL_DAYS` | нет | `365` | Срок хранения вложений |
| `MEDIA_UNATTACHED_TTL_HOURS` | нет | `24` | Срок жизни незавершённых загрузок |
| `EMOJI_MAX_COUNT` | нет | `1000` | Общее число стикеров |
| `EMOJI_USER_MAX_COUNT` | нет | `100` | Число стикеров одного загрузчика; 0 отключает лимит |

Для Compose дополнительно используются `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD`. Они должны совпадать с `DATABASE_URL`.

Секреты:

```bash
openssl rand -hex 32   # CRYPTO_KEY (64 hex)
openssl rand -hex 32   # JWT_SECRET (можно любую длинную случайную строку)
```

Для production также задаётся `MEDIA_HOST_PATH` — путь на хосте, который
монтируется в контейнер как `/app/media`.

В standalone-установке `.env.selfhost` служит источником настроек Compose. По умолчанию `MESSENGER_BIND=127.0.0.1`, `MESSENGER_PORT=8080`, `COOKIE_SECURE=false` (локальный HTTP); внешний HTTPS — [Deployment](DEPLOYMENT.md). Имя проекта `MESSENGER_PROJECT` (по умолчанию `messenger-selfhost`) и путь env-файла `MESSENGER_ENV_FILE` (по умолчанию `.env.selfhost`) задаются окружением при вызове установщика.

## 5. База данных

### Чистая установка

```bash
python -m app.scripts.bootstrap_db
```

Создаёт таблицы по актуальным моделям и ставит Alembic stamp `48_rich_message_content` в одной транзакции. Работает только с пустой БД или с БД, уже находящейся на `48_rich_message_content`. Если БД непустая и неизвестной версии, скрипт прекращает работу.

### Существующая база

Команды ниже предназначены для разработки на отдельной БД. Для рабочей установки следуйте [DEPLOYMENT.md](DEPLOYMENT.md): сначала согласованный бэкап, затем миграция из проверенного нового образа при остановленном старом API.

```bash
python -m alembic upgrade head
```

`alembic/env.py` загружает `.env` и берёт `DATABASE_URL` из окружения. Миграции не выполняются автоматически при старте приложения. Для standalone-обновлений предусмотрен `bash install.sh update /path/to/backup`; внешние VPS-скрипты выполняют миграции отдельно.

### Новая миграция

```bash
python -m alembic revision --autogenerate -m "короткое описание"
# проверьте сгенерированный файл
python -m alembic upgrade head
```

Правила:

- не редактировать уже применённые миграции;
- не переписывать историческую цепочку;
- проверять `upgrade` и `downgrade` на отдельной проверенной копии БД; downgrade может быть намеренно запрещён при наличии данных, например личных кодов в ревизии 38; не очищать рабочую БД ради отката;
- помнить, что `08_drop_old_tables` имеет пустой `downgrade()`, а `11_drop_nonce_tag` удаляет колонки.

## 6. Скрипты обслуживания

| Скрипт | Назначение |
|---|---|
| `python -m app.scripts.bootstrap_db` | Инициализация пустой БД и создание администратора |
| `python -m app.scripts.cleanup_media` | Разовая очистка медиа по TTL (может удалить старые живые вложения) |
| `python -m app.scripts.orphan_media` | Аудит осиротевших файлов; по умолчанию только отчёт |
| `python -m app.scripts.reset_owner_password` | Интерактивное восстановление только основного администратора, с отзывом сеансов; не для обычных QA |
| `python -m app.scripts.check_ready` | Проверка схемы, ключа и зависимостей перед запуском API |

`orphan_media` запускается в окружении API с тем же `MEDIA_DIR` и базой. Отчёт запускается без флагов; режимы `--quarantine`, `--purge`, `--restore` описаны в [OPERATIONS.md](OPERATIONS.md).

## 7. Структура и соглашения

### Backend

- `routers` — только HTTP/WS, валидация и вызов сервиса.
- `services` — транзакции, блокировки, бизнес-правила, публикация событий.
- `repositories` — SQL, блокировки, запросы.
- `models` — SQLAlchemy; связи помечены `lazy="raise"`, чтобы случайный N+1 падал в тестах, а не молча работал медленно. Явно используйте `joinedload`/`selectinload`.
- `ws/notifier.py` формирует типизированные события чатов; сервисы также публикуют приватные события профиля/сеанса.
- `ws/pubsub.py` — единственный модуль, публикующий в Redis.
- Изменения чатов сериализуются блокировкой строки чата (`ChatRepo.lock(chat_id)`); изменения аккаунтов/восстановления — отдельной блокировкой строки пользователя.
- Любое изменение пары контактов начинается с `ContactRepository.lock_pair(a, b)`.
- События изменения сообщений/чатов публикуются после commit; отзыв сеансов при auth-операциях подчиняется отдельному протоколу с блокировкой аккаунта.
- Файлы удаляются только после commit (`remove_files`).

### Frontend

- `services/api.js` — единственная точка HTTP; не вызывайте `fetch` напрямую из компонентов.
- `realtime/transport.js` — только транспорт; `realtime/events.js` — только применение событий; `realtime/sync.js` — только восстановление.
- Состояние — Zustand-срезы; не дублируйте данные в компонентах.
- Текст интерфейса — через `tr()` из `i18n.js`.
- Стили — CSS Modules, темы через `data-theme` и CSS-переменные.

## 8. Линтеры и форматирование

- Frontend: `npm run lint` (ESLint), Prettier-конфиг `.prettierrc`.
- Backend: отдельной настройки линтера в репозитории нет, `ruff` не входит в зависимости. После отдельной установки используйте `ruff check --no-cache app tests examples`.
- Единый style guide для Python не зафиксирован; следуйте существующему стилю (black-подобное форматирование, длина строк ~88).

## 9. Типичные проблемы

| Симптом | Причина | Решение |
|---|---|---|
| `Set POSTGRES_PASSWORD in .env` | Нет `.env` или не заполнен пароль | Создайте `.env` по `.env.example` |
| `Для локального HTTP укажите COOKIE_SECURE=false` | В `.env` `COOKIE_SECURE=true` | Установите `false` для локальной разработки |
| `Непустая БД неизвестной версии` | Bootstrap запущен на существующей БД | Проверьте ревизию и миграции на копии; применяйте штатный процесс обновления |
| `CRYPTO_KEY must be 32 bytes` | Ключ не 64 hex-символа | Для новой пустой БД — новый ключ, для существующей — восстановить исходный ключ из защищённой копии |
| `401` на всех запросах | Access истёк, refresh не сработал | Проверьте cookie, `COOKIE_SECURE`, домен |
| Сообщения отображаются как Base64 | Неверный `CRYPTO_KEY` или старые данные | Восстановите ключ; не меняйте его на существующей базе |
| Порт занят | Другой процесс | Освободите `5432`, `6379`, `8000`, `5173` |
| `npm ci` падает на peer deps | Конфликт версий emoji-mart/React 19 | Используйте `--legacy-peer-deps` |
| Медленная загрузка изображений | Пул из 2 потоков на процесс | Увеличьте количество воркеров, а не пул |

## 10. Git и игнорируемые файлы

`.gitignore` исключает `.env`, `*.key`, `*.pem`, `.venv`, `__pycache__`, `media/`, `app/media/`, `.idea`, `.vscode`, `.venv-tests`. Не коммитьте секреты и пользовательские медиа.

`.dockerignore` использует allowlist: разрешены только requirements, Alembic и `app/`, с дополнительными исключениями медиа, кэшей, ключей, env и локальных docs assets. В образ backend не входят тесты, frontend или локальные резервные копии.

## Подготовка смены бренда

Отображаемое название хранится в [frontend/src/branding.json](../frontend/src/branding.json): `name`, короткое имя PWA `short_name`, логотип-надпись `wordmark`, описание и локальные пути favicon/Apple/PWA иконок. По умолчанию Messenger. Разместите новые иконки в `frontend/public`, PNG соответствующих размеров; для будущей смены изображения лучше использовать новое имя файла, чтобы браузер не показывал кэшированную старую иконку.

После изменения конфигурации выполните из корня:

```bash
python3 frontend/scripts/sync_branding.py
python3 frontend/scripts/sync_branding.py --check
```

Генератор синхронизирует PWA manifest и Python-константу заголовка API. Vite подставляет имя и ссылки в HTML с экранированием, React читает тот же JSON для входа, About, админки и уведомлений. Оба независимых Docker-контекста получают свои проверенные данные; менять частный скрипт webhook не нужно. Соберите оба компонента, проверьте `/version.json`, `/manifest.json`, OpenAPI, интерфейс RU/EN, браузерные уведомления и установленное PWA. Проверка генератора включена в unit-тесты; сценарий `branding` работает с любым тестовым названием.

Не заменяйте механически слово messenger: ключи localStorage/черновиков, cookie, заголовки X-Messenger-*, UUID namespace, WebSocket/service worker события, PWA start_url/идентификатор/область, имена таблиц, Redis и Docker/томов являются техническими идентификаторами совместимости. Смена DNS, Github URL, TLS, Nginx и webhook — отдельная операция после выбора названия. На новом origin браузерные сессии, локальные черновики и PWA не переносятся автоматически.
