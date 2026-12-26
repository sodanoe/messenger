# Разработка

## 1. Требования

| Инструмент | Версия |
|---|---|
| OS | Linux или macOS |
| Python | 3.12+ |
| Node.js | 22.12+ или 24 |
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
5. Запускает PostgreSQL 16 и Redis 7 через `docker-compose.yml`.
6. Выполняет `python -m app.scripts.bootstrap_db`.
7. Запускает Uvicorn с `--reload` на `127.0.0.1:8000`.

При первом запуске bootstrap запросит пароль администратора (от 6 символов до 72 байт UTF-8). Логин — `ADMIN_USERNAME`, по умолчанию `admin`. Для автоматической установки:

```bash
ADMIN_PASSWORD='...' bash setup_local.sh
```

Повторный запуск сохраняет существующий `.env`, пароль администратора и ключи.

### Уже есть PostgreSQL и Redis

```bash
cp .env.example .env
# заполните REPLACE_... и проверьте COOKIE_SECURE=false
bash setup_local.sh --existing-services
```

Скрипт не перезаписывает существующий `.env`.

## 3. Frontend

Во втором терминале:

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

- Откройте `http://127.0.0.1:5173`.
- Vite проксирует `/auth`, `/users`, `/contacts`, `/chats`, `/media`, `/admin`, `/emojis` и `/ws` на `http://127.0.0.1:8000`.
- Другой адрес: `VITE_PROXY_TARGET=http://127.0.0.1:8001 npm run dev`.
- `VITE_API_URL` при локальной разработке оставьте пустым: клиент использует `window.location.origin`.

Проверки:

```bash
cd frontend
npm run lint
npm run build
```

## 4. Конфигурация

`app/core/config.py` читает переменные окружения и `.env` (pydantic-settings, `extra="ignore"`). Неизвестные переменные игнорируются.

| Переменная | Обязательно | По умолчанию | Описание |
|---|---|---|---|
| `DATABASE_URL` | да | — | `postgresql+asyncpg://...` |
| `REDIS_URL` | нет | `redis://localhost:6379` | Redis |
| `JWT_SECRET` | да | — | Ключ HS256 |
| `JWT_EXPIRE_MINUTES` | нет | `15` | Срок access-токена |
| `COOKIE_SECURE` | нет | `true` | `false` только для локального HTTP |
| `CRYPTO_KEY` | да | — | 64 hex-символа (32 байта) |
| `ADMIN_USERNAME` | нет | `admin` | Логин администратора |
| `MESSAGE_WRITE_LIMIT_PER_MINUTE` | нет | `300` | Общий лимит действий с сообщениями на аккаунт в минуту (30–5000) |
| `OUTGOING_WEBHOOK_ALLOWED_HOSTS` | нет | пусто | Точные публичные HTTPS-домены через запятую, пусто отключает воркер |
| `MEDIA_DIR` | нет | `/app/media` | Каталог медиа; локально `./media` |
| `MEDIA_MAX_UPLOAD_MB` | нет | `20` | Лимит загрузки |
| `MEDIA_STORAGE_LIMIT_MB` | нет | `2048` | Лимит хранилища |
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

## 5. База данных

### Чистая установка

```bash
python -m app.scripts.bootstrap_db
```

Создаёт таблицы по актуальным моделям и ставит Alembic stamp `38_personal_recovery` в одной транзакции. Работает только с пустой БД или с БД, уже находящейся на `38_personal_recovery`. Если БД непустая и неизвестной версии, скрипт прекращает работу.

### Существующая база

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
- проверять `upgrade` и `downgrade` на копии БД;
- помнить, что `08_drop_old_tables` имеет пустой `downgrade()`, а `11_drop_nonce_tag` удаляет колонки.

## 6. Скрипты обслуживания

| Скрипт | Назначение |
|---|---|
| `python -m app.scripts.bootstrap_db` | Инициализация пустой БД и создание администратора |
| `python -m app.scripts.cleanup_media` | Разовая очистка медиа по TTL |
| `python -m app.scripts.orphan_media` | Аудит осиротевших файлов; по умолчанию только отчёт |

`orphan_media` запускается в окружении API с тем же `MEDIA_DIR` и базой. Режимы `report`, `quarantine`, `purge`, `restore` описаны в [OPERATIONS.md](OPERATIONS.md).

## 7. Структура и соглашения

### Backend

- `routers` — только HTTP/WS, валидация и вызов сервиса.
- `services` — транзакции, блокировки, бизнес-правила, публикация событий.
- `repositories` — SQL, блокировки, запросы.
- `models` — SQLAlchemy; связи помечены `lazy="raise"`, чтобы случайный N+1 падал в тестах, а не молча работал медленно. Явно используйте `joinedload`/`selectinload`.
- `ws/notifier.py` — единственный модуль, формирующий WS-события.
- `ws/pubsub.py` — единственный модуль, публикующий в Redis.
- Любая запись в чат начинается с `ChatRepo.lock(chat_id)`.
- Любое изменение пары контактов начинается с `ContactRepository.lock_pair(a, b)`.
- Публикация события — только после commit.
- Файлы удаляются только после commit (`remove_files`).

### Frontend

- `services/api.js` — единственная точка HTTP; не вызывайте `fetch` напрямую из компонентов.
- `realtime/transport.js` — только транспорт; `realtime/events.js` — только применение событий; `realtime/sync.js` — только восстановление.
- Состояние — Zustand-срезы; не дублируйте данные в компонентах.
- Текст интерфейса — через `tr()` из `i18n.js`.
- Стили — CSS Modules, темы через `data-theme` и CSS-переменные.

## 8. Линтеры и форматирование

- Frontend: `npm run lint` (ESLint), Prettier-конфиг `.prettierrc`.
- Backend: отдельного настроенного линтера в репозитории нет; есть `.ruff_cache`, но `ruff` не входит в зависимости. Можно использовать `ruff check app tests` после установки отдельно.
- Единый style guide для Python не зафиксирован; следуйте существующему стилю (black-подобное форматирование, длина строк ~88).

## 9. Типичные проблемы

| Симптом | Причина | Решение |
|---|---|---|
| `Set POSTGRES_PASSWORD in .env` | Нет `.env` или не заполнен пароль | Создайте `.env` по `.env.example` |
| `Для локального HTTP укажите COOKIE_SECURE=false` | В `.env` `COOKIE_SECURE=true` | Установите `false` для локальной разработки |
| `Непустая БД неизвестной версии` | Bootstrap запущен на существующей БД | Выполните `alembic upgrade head` |
| `CRYPTO_KEY must be 32 bytes` | Ключ не 64 hex-символа | `openssl rand -hex 32` |
| `401` на всех запросах | Access истёк, refresh не сработал | Проверьте cookie, `COOKIE_SECURE`, домен |
| Сообщения отображаются как Base64 | Неверный `CRYPTO_KEY` или старые данные | Восстановите ключ; не меняйте его на существующей базе |
| Порт занят | Другой процесс | Освободите `5432`, `6379`, `8000`, `5173` |
| `npm ci` падает на peer deps | Конфликт версий emoji-mart/React 19 | Используйте `--legacy-peer-deps` |
| Медленная загрузка изображений | Пул из 2 потоков на процесс | Увеличьте количество воркеров, а не пул |

## 10. Git и игнорируемые файлы

`.gitignore` исключает `.env`, `*.key`, `*.pem`, `.venv`, `__pycache__`, `media/`, `app/media/`, `.idea`, `.vscode`, `.venv-tests`. Не коммитьте секреты и пользовательские медиа.

`.dockerignore` дополнительно исключает `tests/`, `deploy/`, `*.sh`, compose-файлы, `*.md`, `frontend/` и `node_modules` — в образ backend попадает только рантайм-код.
