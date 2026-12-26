# messenger

[История версий (CHANGELOG)](CHANGELOG.md) · [Roadmap](docs/ROADMAP.md)

Мессенджер для собственного сервера на FastAPI и React: личные и групповые чаты, обмен изображениями и файлами, реакции, ответы, статусы прочтения и доставка сообщений в реальном времени.

> Это self-hosted-проект для личного или командного использования. Сообщения шифруются на сервере (AES-256-GCM), но это **не** сквозное шифрование (E2EE): ключ хранится на сервере вместе с данными.

## Возможности

**Чаты и сообщения**
- личные и групповые чаты;
- публичные и приватные командные каналы, каталог, самостоятельное вступление и приглашения;
- текст, изображения, закрытые файловые вложения и ответы на сообщения;
- треды с отдельной историей, вложениями, черновиками и восстановлением после удаления корня;
- @упоминания участников, подсказки имён и отдельный список обращений с переходом к сообщению;
- редактирование и удаление своих сообщений;
- emoji-реакции, включая кастомные стикеры;
- кликабельные ссылки и блоки кода с подсветкой синтаксиса;
- поиск по зашифрованной истории доступных чатов и тредов, с переходом к сообщению;
- галерея изображений чата, ограничение квот файлов и очистка после последней ссылки.

**Доставка и синхронизация**
- WebSocket + Redis Pub/Sub с поддержкой нескольких воркеров API;
- идемпотентная отправка через `client_id` и повтор при сбое;
- восстановление пропущенных событий после переподключения (`/changes`);
- статусы прочтения и счётчики непрочитанного;
- виртуализированная история для больших чатов.

**Пользователи**
- регистрация по одноразовым инвайт-кодам;
- каталог сотрудников, поиск пользователей, личные блокировки, закрытие диалогов без потери истории;
- компактный рабочий интерфейс с независимой цветовой темой;
- профиль: имя, статус и аватар, онлайн и последнее посещение с настройкой приватности;
- смена пароля, восстановление забытого пароля одноразовым кодом от администратора без SMTP, список активных устройств и отзыв сессий.

**Администрирование**
- полноэкранная админ-панель, управление инвайтами, аккаунтами, ролями и сессиями;
- деактивация без уничтожения рабочей истории;
- отдельные боты, ограниченные API-токены, входящие и подписанные исходящие вебхуки (исходящие выключены по умолчанию);
- настройки обработки изображений через API.

**Интерфейс**
- адаптивный веб-интерфейс и PWA-манифест;
- тёмная, светлая и системная темы;
- русский и английский язык;
- браузерные уведомления и звук, пока веб-клиент открыт и поддерживает соединение. **При закрытой вкладке или остановленном браузере новых уведомлений нет:** серверный Web Push не реализован. После повторного открытия синхронизируются сообщения и непрочитанные.

## Стек

| Слой | Технологии |
|---|---|
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic 2 |
| База данных | PostgreSQL 16 |
| Кэш и Pub/Sub | Redis 7 |
| Realtime | WebSocket + Redis Pub/Sub |
| Аутентификация | JWT (HS256), refresh cookie, bcrypt |
| Шифрование | AES-256-GCM (серверное) |
| Frontend | React 19, Vite 8, Zustand 5, CSS Modules |
| Медиа | Pillow, pillow-heif |
| Инфраструктура | Docker, Docker Compose, Nginx |

## Архитектура

```mermaid
flowchart LR
    U[Браузер] -->|HTTPS / WSS| N[Nginx]
    N -->|HTTP / WebSocket| A[FastAPI]
    A --> P[(PostgreSQL)]
    A --> R[(Redis)]
    A --> M[(Каталог медиа)]
```

Backend — модульный монолит с разделением `routers → services → repositories → models`. PostgreSQL остаётся источником истины, Redis отвечает за Pub/Sub, presence и сессии. Подробное описание — в [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Быстрый старт

### Self-hosted установка

Требования: Linux, Docker Engine, Compose v2, Bash, curl и openssl. Python, Node.js и Nginx на хосте не нужны.

```bash
git clone <repo-url>
cd messenger
bash install.sh
```

Откройте [http://127.0.0.1:8080](http://127.0.0.1:8080), войдите как `admin` с паролем, который запросил установщик. По умолчанию порт доступен только на машине установки. Ключи и данные сохраняются при повторном запуске. Для обслуживания: `bash install.sh --help` (backup, restore, update). Для HTTPS, резервных копий и настройки сети см. [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Локальная разработка

Требования: Linux или macOS, Bash, Python 3.12, Node.js 22.12+ или 24, npm, Docker и Compose v2. Должны быть свободны порты `5432`, `6379`, `8000` и `5173`.

```bash
git clone <repo-url>
cd messenger

# Создаст .env со случайными ключами, .venv, локальные PostgreSQL и Redis,
# подготовит пустую БД и спросит пароль администратора.
bash setup_local.sh
```

Во втором терминале запустите фронтенд:

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

Откройте [http://127.0.0.1:5173](http://127.0.0.1:5173) и войдите как администратор (по умолчанию `admin`). API-документация доступна на [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). Для регистрации второго пользователя создайте инвайт в профиле администратора.

Если PostgreSQL 16 и Redis 7 уже запущены локально, подготовьте `.env` по `.env.example` и запустите:

```bash
bash setup_local.sh --existing-services
```

## Конфигурация

| Переменная | По умолчанию | Назначение |
|---|---|---|
| `DATABASE_URL` | — | PostgreSQL, драйвер `postgresql+asyncpg` |
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD` | — | Параметры контейнера БД, должны совпадать с `DATABASE_URL` |
| `REDIS_URL` | `redis://localhost:6379` | Redis для сессий, Pub/Sub и presence |
| `JWT_SECRET` | — | Ключ подписи JWT |
| `JWT_EXPIRE_MINUTES` | `15` | Срок жизни access-токена |
| `COOKIE_SECURE` | `true` | `false` только для локального HTTP |
| `CRYPTO_KEY` | — | 64 hex-символа (32 байта) для AES-256-GCM |
| `ADMIN_USERNAME` | `admin` | Имя администратора |
| `MESSAGE_WRITE_LIMIT_PER_MINUTE` | `300` | Общий защитный лимит действий с сообщениями на аккаунт за минуту |
| `OUTGOING_WEBHOOK_ALLOWED_HOSTS` | пусто | Точные разрешённые публичные HTTPS-домены; пусто отключает исходящие вебхуки |
| `MEDIA_DIR` | `/app/media` | Каталог медиафайлов (локально `./media`) |
| `MEDIA_MAX_UPLOAD_MB` | `20` | Максимальный размер загрузки |
| `MEDIA_STORAGE_LIMIT_MB` | `2048` | Лимит хранилища медиа |
| `MEDIA_USER_LIMIT_MB` | `0` | Квота вложений пользователя в МиБ, 0 отключает проверку |
| `MEDIA_MIN_FREE_MB` | `128` | Резерв места для новых загрузок в МиБ |
| `MEDIA_MAX_SIZE` | `1024` | Максимальная сторона изображения, px |
| `MEDIA_COLORS` | `64` | Legacy-параметр палитры; сейчас не применяется |
| `MEDIA_QUALITY` | `55` | Качество JPEG |
| `MEDIA_TTL_DAYS` | `365` | Срок хранения вложений |
| `MEDIA_UNATTACHED_TTL_HOURS` | `24` | Срок жизни незавершённых загрузок |
| `EMOJI_MAX_COUNT` | `1000` | Общее число стикеров |
| `EMOJI_USER_MAX_COUNT` | `100` | Число стикеров пользователя; 0 отключает лимит |

Полное описание переменных и принципы настройки — в [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## Продакшен

Для production используется `docker-compose.prod.yml` и Nginx с TLS. Порядок установки, миграции, backup и ограничения — в [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Кратко:

1. Подготовьте `.env` для production и замените плейсхолдеры.
2. Соберите образ backend и статическую сборку frontend.
3. Запустите `docker compose -f docker-compose.prod.yml up -d`.
4. Для пустой БД выполните `python -m app.scripts.bootstrap_db`, для существующей — `python -m alembic upgrade head`.
5. Настройте Nginx: статика SPA, прокси `/media`, `/ws` и API.

## Тесты

Тесты — интеграционные и запускаются против отдельного тестового стенда с собственной PostgreSQL, Redis и каталогом медиа. Не запускайте их на production.

```bash
source .venv/bin/activate
python -m pip install -r requirements-test.txt
export BASE_URL=http://127.0.0.1:8000
export REDIS_URL=redis://127.0.0.1:6379/0
read -rsp 'Пароль администратора тестового стенда ' ADMIN_PASSWORD
export ADMIN_PASSWORD
python -m pytest -q tests
node --experimental-vm-modules --test tests/client/*.test.mjs
(cd frontend && npm run lint && npm run build)
```

Подробности, браузерные сценарии и проверка двух процессов API — в [docs/TESTING.md](docs/TESTING.md).

## Структура проекта

```text
├── app/                    # Backend
│   ├── core/               # Конфигурация, БД, JWT, Redis
│   ├── crypto/             # AES-256-GCM
│   ├── models/             # SQLAlchemy-модели
│   ├── repositories/       # Доступ к данным
│   ├── services/           # Бизнес-логика
│   ├── routers/            # HTTP и WebSocket endpoints
│   ├── schemas/            # Pydantic-схемы
│   ├── scripts/            # Bootstrap и обслуживание медиа
│   └── ws/                 # WebSocket-менеджер и Redis Pub/Sub
├── alembic/                # Миграции PostgreSQL
├── deploy/                 # Шаблон VPS, health-check и standalone-утилиты
│   └── selfhost/           # Compose и install/backup/restore/update реализации
├── frontend/               # React-клиент
│   └── src/
│       ├── components/     # ChatWindow, Sidebar, MessageItem, панели
│       ├── hooks/          # WebSocket, загрузка медиа, уведомления
│       ├── pages/          # ChatPage, LoginPage
│       ├── realtime/       # transport, events, sync
│       ├── services/       # API-клиент
│       ├── store/          # Zustand-срезы состояния
│       └── utils/          # Форматирование сообщений
├── tests/                  # unit, integration, client, browser, ops, support
├── install.sh              # Единая команда установки, backup/restore и update
├── setup_local.sh          # Локальная разработка
├── Dockerfile              # Multi-stage образ backend
├── docker-compose.yml      # Локальная разработка: PostgreSQL и Redis
└── docker-compose.prod.yml # Существующий VPS-стек (без SPA)
```

## Документация

- [Архитектура](docs/ARCHITECTURE.md) — компоненты, потоки данных, модель консистентности.
- [Модель данных](docs/DATA_MODEL.md) — таблицы, ограничения, ключи Redis, миграции.
- [HTTP API и WebSocket](docs/API.md) — v1, эндпоинты, события, ошибки.
- [Roadmap](docs/ROADMAP.md) — направление развития и этапы к 1.0.
- [Предрелизная ревизия](docs/AUDIT_1.0.md) — проверенные исправления и оставшиеся условия 1.0.
- [Безопасность](docs/SECURITY.md) — аутентификация, авторизация, шифрование, ограничения.
- [Разработка](docs/DEVELOPMENT.md) — локальный запуск, конфигурация, соглашения.
- [Тестирование](docs/TESTING.md) — наборы тестов и изолированный стенд.
- [Деплой](docs/DEPLOYMENT.md) — production, Nginx, миграции, backup.
- [Эксплуатация](docs/OPERATIONS.md) — медиа, очистка, диагностика.
- [Архитектурные решения](docs/DECISIONS.md) — ADR и их последствия.

## Безопасность

- Пароли хранятся в bcrypt; access-токен живёт 15 минут по умолчанию, refresh — в HttpOnly cookie.
- Сессии можно отозвать: выход завершает текущую сессию, смена пароля инвалидирует все устройства.
- Тексты сообщений шифруются AES-256-GCM на сервере. Это защищает от чтения базы без ключа, но не является E2EE.
- Приватные медиа и файлы отдаются после проверки прав; изображения перекодируются Pillow, обычные вложения выдаются только на скачивание.
- Вход ограничен 5 попытками в минуту на пару IP/имя, дополнительно действует общий лимит IP и аккаунта.

Известные ограничения и рекомендации перед публичным запуском — в [docs/SECURITY.md](docs/SECURITY.md).

## Лицензия

MIT
