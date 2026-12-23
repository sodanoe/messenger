# messenger

Мессенджер на FastAPI и React для собственного сервера.

**Обновление с ревизии 12 до 13 описано в [UPDATE_3_RU.md](UPDATE_3_RU.md). Сначала обновите схему и все процессы API, затем веб-клиент.**

---

## Стек

### Бэкенд
| | |
|---|---|
| Runtime | Python 3.12 |
| Фреймворк | FastAPI |
| ORM | SQLAlchemy (async) + Alembic |
| БД | PostgreSQL 16 |
| Кэш / Pub-Sub | Redis 7 |
| Авторизация | JWT (access + refresh токены) |
| Шифрование | AES-256-GCM (серверное) |
| Realtime | WebSockets + Redis Pub/Sub |
| Образ | Python 3.12 Alpine, multi-stage build |

### Фронтенд
| | |
|---|---|
| Фреймворк | React 19 + Vite |
| Состояние | Zustand |
| Роутинг | React Router v7 |
| Emoji | emoji-mart |
| 3D | Three.js + React Three Fiber |
| Уведомления | react-hot-toast |
| PWA | Web App Manifest + Service Worker |

---

## Функциональность

**Чаты**
- Личные и групповые чаты
- Ответы на сообщения (reply)
- Emoji-реакции на сообщения
- Доставка в реальном времени через WebSocket + Redis Pub/Sub (multi-worker)

**Медиа**
- Загрузка изображений (сжатие на сервере через Pillow, лимит 20 МБ)
- Автоматическая очистка файлов старше `MEDIA_TTL_DAYS` дней

**Пользователи**
- Регистрация по инвайт-кодам (инвайты создаёт администратор)
- Контакты с блокировкой
- Поиск пользователей

**Безопасность**
- Шифрование сообщений AES-256-GCM
- Rate limiting на авторизацию
- WebSocket-подключение через одноразовые тикеты

**Администрирование**
- Выпуск приглашений в профиле администратора
- Настройки обработки изображений через API

---

## Структура репозитория

```
├── app/                    # Бэкенд
│   ├── core/               # Конфиг, БД, JWT, Redis
│   ├── models/             # SQLAlchemy модели
│   ├── repositories/       # Слой доступа к БД
│   ├── services/           # Бизнес-логика
│   ├── routers/            # FastAPI эндпоинты
│   ├── ws/                 # WebSocket менеджер + Redis Pub/Sub
│   └── crypto/             # AES-GCM шифрование
├── alembic/                # Миграции БД
├── tests/                  # pytest: auth, chats, ws, media, security...
├── frontend/               # Фронтенд
│   └── src/
│       ├── components/     # ChatWindow, Sidebar, MessageItem...
│       ├── pages/          # ChatPage, GroupsPage, ContactsPage, LoginPage
│       ├── services/       # API-клиент
│       ├── store/          # Zustand store
│       └── hooks/          # useWebSocket, useMediaUpload, useNotifications
├── deploy/                 # шаблон Nginx для API
├── Dockerfile              # Multi-stage, Alpine
├── docker-compose.yml      # Локальная разработка
└── docker-compose.prod.yml # Продакшн
```

---

## Локальный запуск

Для локальной разработки на Linux или macOS нужны Bash, Python 3.12 с venv, Node.js 22.12+ или 24, npm, Docker и Compose v2 с поддержкой `--wait`. Нужны свободные порты 5432, 6379, 8000 и 5173. Работайте из корня проекта в отдельной копии без серверного `.env`.

```bash
bash setup_local.sh
```

Скрипт один раз создаст `.env` со случайными ключами, установит зависимости в `.venv`, запустит локальные PostgreSQL и Redis, подготовит пустую БД и спросит пароль администратора. Пароль от 6 символов до 72 байт UTF-8. Логин по умолчанию `admin`. Повторный запуск сохраняет пароль и ключи. Для автоматической установки можно передать пароль через переменную окружения `ADMIN_PASSWORD`.

Если у вас уже есть отдельные локальные PostgreSQL 16 и Redis 7, подготовьте собственный `.env` по `.env.example` и запустите `bash setup_local.sh --existing-services`. Замените все `REPLACE_...`, задайте совпадающие параметры подключения и два независимых секрета. Для каждого можно выполнить `openssl rand -hex 32`. Существующий `.env` скрипт не переписывает.

В другом терминале запустите фронтенд.

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

Откройте [мессенджер](http://127.0.0.1:5173) и войдите как администратор. Документация API доступна [на порту 8000](http://127.0.0.1:8000/docs). Для регистрации второго пользователя создайте инвайт через профиль администратора.

Vite проксирует HTTP, медиа и WebSocket на `http://127.0.0.1:8000`. Для изменения адреса локального сервера задайте `VITE_PROXY_TARGET`. Оставьте `VITE_API_URL` пустым при локальной разработке. Если порт занят, проверьте фактический адрес в выводе Vite.

## Конфигурация

| Переменная | Назначение |
|---|---|
| `DATABASE_URL` | Адрес PostgreSQL с драйвером `postgresql+asyncpg` |
| `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD` | Настройки контейнера, должны совпадать с URL |
| `REDIS_URL` | URL выделенного Redis. Нужен для сессий, уведомлений и статусов |
| `JWT_SECRET` | Отдельный случайный ключ подписи |
| `JWT_EXPIRE_MINUTES` | Срок жизни access-токена. По умолчанию 15 минут, в production Compose задаётся отдельно |
| `CRYPTO_KEY` | Действующий ключ шифрования истории, 64 шестнадцатеричные цифры |
| `COOKIE_SECURE` | По умолчанию `true`. Значение `false` только для локального HTTP |
| `ADMIN_USERNAME` | Имя администратора, по умолчанию `admin` |
| `MEDIA_DIR` | Каталог файлов. Локально `./media`, в контейнере `/app/media` |
| `MEDIA_MAX_UPLOAD_MB` | Максимальный размер файла, по умолчанию 20 МБ |
| `MEDIA_TTL_DAYS`, `MEDIA_STORAGE_LIMIT_MB` | Автоочистка вложений по возрасту и объёму. По умолчанию 365 дней и 2048 МБ |

После остановки Uvicorn можно остановить локальные контейнеры командой `docker compose -f docker-compose.yml stop`. Сохраните локальный `.env`, если хотите читать историю при следующем запуске.

## Схема

Для чистой установки `python -m app.scripts.bootstrap_db` создаёт таблицы по актуальным моделям и фиксирует `13_delivery` в одной транзакции. Историческая цепочка миграций рассчитана на уже существовавшие таблицы. Для пустой БД используйте указанный выше скрипт. Он прекращает работу при неизвестной непустой схеме. Старые миграции оставлены без изменений. Для действующей базы на `12_add_avatars` примените `python -m alembic upgrade head` с кодом этой версии. Переинициализация не требуется.

## Тесты

Используйте только отдельные тестовые БД, Redis и каталог медиа. Тесты создают и удаляют данные, меняют счётчики входа. На локальном HTTP передайте пароль администратора через окружение. Запустите API и откройте второй терминал в корне.

```bash
source .venv/bin/activate
python -m pip install -r requirements-test.txt
export BASE_URL=http://127.0.0.1:8000
export REDIS_URL=redis://127.0.0.1:6379/0
read -rsp 'Пароль администратора тестового стенда ' ADMIN_PASSWORD
export ADMIN_PASSWORD
python -m pytest -q tests
node --experimental-vm-modules --test tests/review-client.test.mjs
(cd frontend && npm run lint && npm run build)
```

Для проверки двух процессов запустите ещё один `python -m uvicorn app.main:app --host 127.0.0.1 --port 8001` на тех же БД и Redis и задайте `SECOND_BASE_URL=http://127.0.0.1:8001` в окружении pytest. Иначе один тест будет пропущен. Для тестов Node используйте Node.js 24.

Браузерный сценарий требует работающих API и Vite. После серии входов дождитесь сброса минутного ограничения.

```bash
python -m pip install playwright
python -m playwright install chromium
WEB_URL=http://127.0.0.1:5173 python tests/browser_smoke.py
unset ADMIN_PASSWORD
```

Для отдельной проверки большой истории запустите `WEB_URL=http://127.0.0.1:5173 python -m tests.browser_long_history` в той же тестовой среде с заданным `ADMIN_PASSWORD`. Запускайте сценарии по отдельности с учётом минутного ограничения на вход. Этот сценарий создаёт тестовую группу, проверяет виртуализацию на 1 000 сообщениях и восстановление 112 сообщений после разрыва WebSocket.

## Обслуживание медиа

Для отчёта о файлах без записи в БД используйте `python -m app.scripts.orphan_media` в окружении API с тем же каталогом медиа. По умолчанию файлы не изменяются. Карантин, восстановление и удаление описаны в [UPDATE_3_RU.md](UPDATE_3_RU.md).

## Деплой

Порядок обновления этой версии описан в [UPDATE_3_RU.md](UPDATE_3_RU.md). Проверьте адрес API в `frontend/.env.production`. Корневой `deploy.sh` является шаблоном, в том числе копирует локальный `.env` и заменяет конфигурацию Nginx. Перед использованием адаптируйте его к серверу. Он не публикует клиентскую сборку.

## Лицензия

MIT
