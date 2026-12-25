# Деплой

## Self-hosted: отдельный полный стек

Новая установка не требует VPS-скрипта, отдельного Nginx, Node.js или Python на хосте. Нужны Docker Engine, Compose v2 с `up --wait`, Bash, curl, openssl.

```bash
bash install.sh
```

Установщик создаёт `.env.selfhost` с правами 600 и независимыми случайными ключами, собирает backend и frontend, запускает PostgreSQL/Redis, инициализирует пустую БД через `bootstrap_db` и запускает API и SPA за Nginx. Пароль администратора задаётся интерактивно при первом запуске (можно передать `ADMIN_PASSWORD` через окружение для автоматизации, не сохраняйте его в файле). Повторный запуск сохраняет администратора и `.env.selfhost`; неизвестная версия БД отклоняется. Для обновлений схемы используйте процедуру с предварительным бэкапом и Alembic, а не чистую инициализацию.

По умолчанию `http://127.0.0.1:8080` — только локальный доступ. БД, Redis и API не публикуют порты. Отдельные именованные тома содержат PostgreSQL, Redis и медиа; не удаляйте их через `down -v`. Команды управления:

```bash
docker compose -p messenger-selfhost --env-file .env.selfhost -f compose.selfhost.yml ps
docker compose -p messenger-selfhost --env-file .env.selfhost -f compose.selfhost.yml logs -f app
docker compose -p messenger-selfhost --env-file .env.selfhost -f compose.selfhost.yml down
```

`MESSENGER_PORT` в `.env.selfhost` меняет порт (по умолчанию 8080). Не публикуйте обычный HTTP в интернет или недоверенную сеть: для удалённого доступа держите bind на loopback, настройте внешний HTTPS-прокси/туннель, измените `COOKIE_SECURE=true` и перезапустите стек. Если внешний прокси не передаёт доверенный адрес пользователя, rate limit на вход будет общим для его клиентов. Не используйте `MESSENGER_BIND=0.0.0.0` без понимания этого риска.

Для отдельной тестовой установки задайте `MESSENGER_PROJECT` и `MESSENGER_ENV_FILE` (вне репозитория), а также отдельный порт. Прогон чистой установки (Python 3 + websockets>=13): `bash tests/install_smoke.sh` создаёт случайный изолированный проект, проверяет SPA, API, создание сообщения и повторную установку, удаляет только его тома.

### Резервная копия и перенос установки

```bash
# Абсолютный путь вне репозитория, ещё не существующий каталог:
bash backup.sh /srv/backups/messenger-2026-12-25
```

Скрипт проверяет готовность, временно останавливает только API и SPA выбранного self-hosted стека, сохраняет согласованную копию PostgreSQL, медиа, конфигурации с ключами и постоянных данных Redis (статусы, настройки медиа, позиции прочтения), метаданные версии схемы и ID образов. После успеха или ошибки пытается возобновить работу исходного стека. Это краткая плановая недоступность: выбирайте подходящее время и не запускайте параллельно обновление. Каталог создаётся с правами 700, файлы с правами 600. `SHA256SUMS` защищает от случайного повреждения, не от умышленной подмены. Бэкап содержит конфиденциальную информацию, включая секреты и медиа; шифруйте его перед переносом/хранением и не коммитьте в Git.

Восстанавливайте на новом хосте или в новом, пустом Compose-проекте. На машине должны быть локальные образы той версии, с которой создан бэкап (см. офлайн-перенос ниже). Укажите другой порт, если исходная установка работает на том же хосте. Например:

```bash
# На новом сервере, где ещё нет messenger-selfhost и .env.selfhost:
bash restore.sh /srv/backups/messenger-2026-12-25
```

`restore.sh` проверяет контрольные суммы, отсутствие существующих контейнеров, сети, томов и env-файла, импортирует БД, медиа и постоянные параметры Redis, проверяет ключ и готовность, лишь затем запускает API и SPA. Старые refresh-сессии, access-токены, WS-тикеты и presence не восстанавливаются: пользователи войдут заново. По умолчанию восстановленная установка доступна только на loopback HTTP; настройте HTTPS до сетевого доступа. При ошибке исходные данные не изменяются; частично восстановленный **новый** проект остаётся для диагностики, не выдаётся за успешный. Не запускайте восстановление в рабочий проект.

Для теста или миграции на том же хосте можно задать новое имя через `MESSENGER_PROJECT`, новый `MESSENGER_ENV_FILE` вне репозитория и `MESSENGER_PORT`, предварительно присвоив подготовленным образам соответствующие теги `<project>-api:local` и `<project>-web:local`. Не переключайте реальный трафик, пока не проверены вход, история и медиа.

### Обновление self-hosted установки

Перед обновлением скачайте/проверьте нужный релиз и перейдите на его Git-коммит. Запустите в checkout нового релиза:

```bash
bash update.sh /srv/backups/messenger-before-update
```

Скрипт собирает новые образы под отдельным временным тегом, не останавливая текущий API. Затем сохраняет старые образы под тегом `pre-update-*`, останавливает API/SPA и создаёт согласованный бэкап через `backup.sh --keep-stopped`. Применяет Alembic из кандидата, проверяет ключ, версию схемы и зависимости до запуска новых контейнеров. Не запускайте обновление одновременно с ручным деплоем. Требуется доступ к зависимостям при сборке; для нового офлайн-релиза предварительно подготовьте совместимые образы.

Если проверка после начала миграции не прошла, скрипт пытается оставить API/SPA остановленными, поскольку старая версия может быть несовместима с уже изменившейся БД. Бэкап и старые образы остаются. Не делайте автоматический downgrade или `down -v`: для безопасного отката восстановите бэкап в новый стек на старых образах и проверьте его перед переключением трафика. В ходе работы пользователи временно не смогут писать в чат.

### Установка без доступа к интернету

На машине с интернетом и той же архитектурой процессора, в checkout нужного коммита:

```bash
bash install.sh --prepare-images
docker save postgres:16-alpine redis:7-alpine messenger-selfhost-api:local messenger-selfhost-web:local | gzip > messenger-images.tar.gz
sha256sum messenger-images.tar.gz > messenger-images.tar.gz.sha256
```

Перенесите архив, контрольную сумму и checkout того же коммита на изолированный сервер. **Не переносите `.env.selfhost` с машины сборки**: установка создаст независимые ключи. Docker и Compose v2 должны быть установлены заранее.

```bash
sha256sum -c messenger-images.tar.gz.sha256
docker load -i messenger-images.tar.gz
bash install.sh --offline
```

`--offline` проверяет наличие всех четырёх образов и никогда не собирает их и не обращается к registry. Документация Swagger UI и ReDoc (включая JS, CSS и иконки) входит в backend-образ; обращения к CDN и Google Fonts не нужны. В чатах внешние ссылки, если пользователи их отправляют, могут вести в интернет; сам сервис не требует исходящего подключения для штатной работы.

Ниже — прежняя схема VPS. Она не изменяется установщиком.

## 1. Production-топология

```text
Internet
   │
   ▼
Nginx (TLS, статика SPA, прокси)
   │ 127.0.0.1:8000
   ▼
Docker Compose
   ├── app    (FastAPI + Uvicorn, образ messenger-backend)
   ├── db     (PostgreSQL 16, без публикации порта)
   └── redis  (Redis 7, только 127.0.0.1)
```

Медиа — bind mount на хосте. Все сервисы, кроме `app`, не публикуют порты наружу. `app` публикуется только на `127.0.0.1:8000`, поэтому извне доступен только Nginx.

## 2. Требования

- Linux VPS (Ubuntu/Debian), 2+ CPU, 2+ GB RAM, диск под PostgreSQL и медиа.
- Docker Engine и Docker Compose v2.
- Nginx.
- Certbot (Let's Encrypt).
- Домен с A-записью на сервер.
- Открытые порты 80 и 443.

## 3. Подготовка `.env`

Скопируйте `.env.prod.example` в `.env` и заполните:

```dotenv
POSTGRES_USER=messenger
POSTGRES_PASSWORD=<сильный пароль>
POSTGRES_DB=messenger

MEDIA_HOST_PATH=/home/your_vps_user/messenger/media

JWT_SECRET=<openssl rand -hex 32>
JWT_EXPIRE_MINUTES=60

CRYPTO_KEY=<64 hex-символа: openssl rand -hex 32>

ADMIN_USERNAME=admin
COOKIE_SECURE=true
```

Обязательно:

- `CRYPTO_KEY` — ровно 64 hex-символа (32 байта). Потеря ключа делает историю нечитаемой.
- `JWT_SECRET` и `CRYPTO_KEY` — независимые значения.
- `COOKIE_SECURE=true` при HTTPS.
- `.env` не коммитится и не попадает в Docker-образ.

`MEDIA_HOST_PATH` — абсолютный путь на хосте, который монтируется в контейнер
как `/app/media`. Каталог должен существовать и быть доступен на запись
пользователю контейнера. Если путь не задан, Compose прекратит работу
с ошибкой `Set MEDIA_HOST_PATH in .env`.

## 4. Сборка

### Backend

```bash
docker build -t messenger-backend:latest .
```

Dockerfile — multi-stage: зависимости ставятся в builder, в финальный образ копируются только рантайм-библиотеки и код. Контейнер работает от непривилегированного `appuser`.

### Frontend

```bash
cd frontend
npm ci --legacy-peer-deps
npm run build
```

Результат — `frontend/dist/`. Скопируйте содержимое в каталог Nginx, например `/var/www/messenger`. Для same-origin deployment оставьте `VITE_API_URL` пустым: клиент будет использовать текущий origin.

Для Docker-сборки из корня репозитория передавайте `--build-arg VITE_BUILD_SHA="$(git rev-parse --short=12 HEAD)"` (см. [frontend/README.md](../frontend/README.md)). Проверяйте `/version.json` после каждой публикации и сравнивайте с SHA в профиле или на экране входа. Пример Nginx для SPA: `location = /version.json { try_files $uri =404; add_header Cache-Control "no-store"; }`.


## 5. Первый запуск

```bash
# 1. Запустить БД и Redis
docker compose -f docker-compose.prod.yml up -d db redis

# 2. Запустить приложение (или весь стек)
docker compose -f docker-compose.prod.yml up -d app

# 3. Пустая БД: создать таблицы и администратора
docker compose -f docker-compose.prod.yml exec \
  -e ADMIN_PASSWORD='<пароль>' app python -m app.scripts.bootstrap_db

# 4. Существующая БД: применить миграции
docker compose -f docker-compose.prod.yml exec app python -m alembic upgrade head
```

Приложение не выполняет миграции автоматически. Если запустить его до инициализации БД, оно может стартовать, но запросы к БД будут падать.

Проверка:

```bash
bash deploy/check-ready.sh
docker compose -f docker-compose.prod.yml ps
```

## 6. Nginx

Шаблон `deploy/nginx_vps.conf` проксирует **всё** на API и не раздаёт SPA. Для production нужен конфиг, который:

1. терминирует TLS;
2. раздаёт статическую сборку SPA;
3. проксирует API, WebSocket и медиа.

Пример:

```nginx
server {
    listen 80;
    server_name messenger.example.com;
    return 301 https://$host$request_uri;
}

server {
    listen 443 ssl http2;
    server_name messenger.example.com;

    ssl_certificate     /etc/letsencrypt/live/messenger.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/messenger.example.com/privkey.pem;

    root /var/www/messenger;
    index index.html;
    client_max_body_size 25M;

    # SPA
    location / {
        try_files $uri $uri/ /index.html;
    }

    # API, WebSocket, медиа, Swagger
    location ~ ^/(api/v1|auth|users|contacts|chats|media|admin|emojis|ws|docs|openapi\.json)(/|$) {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;

        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Authorization     $http_authorization;
        proxy_set_header Upgrade           $http_upgrade;
        proxy_set_header Connection        "upgrade";

        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        proxy_connect_timeout 10s;
        proxy_cache off;
    }
}
```

`Authorization` обязателен: приватные медиа загружаются с Bearer. `Upgrade`/`Connection` — для WebSocket. `client_max_body_size 25M` должен быть больше `MEDIA_MAX_UPLOAD_MB`.

Для `/media/emojis/*` можно отдавать напрямую из `MEDIA_DIR/emojis`, но в текущей схеме их отдаёт FastAPI StaticFiles.

**Важно при переходе на v1:** проксируйте `/api/v1/` без удаления префикса (у `proxy_pass` нет завершающего `/`). Новый React-клиент использует только v1 для API и WebSocket. Путь refresh-cookie изменился, поэтому старым сессиям может потребоваться однократный повторный вход. Legacy API остаётся для совместимости.

Не используйте `alias` или `root` для всего `/media/`: это обходит проверку членства/владения в FastAPI. Удалите такое правило (либо замените на прокси с Authorization, без кеширования) и оставьте только API-маршрут. Уже закешированные публично файлы невозможно отозвать задним числом. До выкладки проверьте `nginx -t`, после reload — что GET случайного тестового пути `/media/private-check.jpg` без токена возвращает `401` и тот же запрос через `/api/v1/media/private-check.jpg` тоже возвращает `401`. Проверяйте доступ к реальным вложениям только под тестовыми пользователями.


## 7. `deploy.sh`

Запуск из корня репозитория — `bash deploy.sh`. Это **шаблон**, а не готовый универсальный деплой. Перед использованием:

- замените `REMOTE_USER`, `REMOTE_HOST`, `REMOTE_DIR`, `SSH_KEY`, `DOMAIN`;
- проверьте, что на сервере есть `docker-compose` (скрипт использует v1-команду; на новых системах может быть только `docker compose`);
- проверьте `MEDIA_HOST_PATH` в `.env` — это путь на хосте, который монтируется в `/app/media`;
- заранее подготовьте серверный `.env`. Для восстановления используйте исходный ключ из защищённой копии.

Что скрипт делает:

1. Собирает образ `messenger-backend` локально.
2. `docker save` → rsync на сервер → `docker load`.
3. Копирует Compose, проверку готовности и шаблон Nginx.
4. Проверяет серверный `.env` и совпадение ключа с `.crypto-key`, если файл есть. Секреты не меняет.
5. Перезапускает стек и настраивает Nginx + Certbot.

Чего скрипт **не** делает:

- не собирает и не публикует frontend;
- не выполняет `bootstrap_db` и `alembic upgrade head`;
- не делает бэкап;
- не проверяет успешность миграций.

Эти шаги нужно выполнять отдельно.

### Внешний webhook с server_deploy.sh

Сохраните отдельный серверный `$DATA/.env`. Не запускайте корневой `deploy.sh` в дополнение к webhook.
После обновления checkout проверьте `deploy/server_deploy.patch` относительно установленного скрипта
из каталога, где находится `server_deploy.sh`, командой
`patch --dry-run -p1 < /path/to/messenger/deploy/server_deploy.patch`.
Примените изменения вручную после проверки. Перед выкладкой убедитесь, что каталог медиа уже создан и доступен пользователю контейнера. Сначала проверьте цель `tests` на отдельном стенде.

Патч сохраняет цели backend/frontend/all/tests и сборку candidate.
Оба API временного стенда после bootstrap и рабочий API после пересоздания должны пройти
`bash deploy/check-ready.sh http://127.0.0.1:PORT`. После миграции и до смены тега latest
контейнер candidate выполняет `python -m app.scripts.check_ready` с тем же Compose override.
Ошибка останавливает выкладку. Уже выполненные миграции автоматически не откатываются.
При пустой БД ключ можно проверить только по формату. Если есть история, один из трёх последних
непустых шифротекстов должен читаться. При отказе восстановите ключ из резервной копии и
проверьте целостность записей. Не генерируйте новый ключ для существующей базы.

Версии Python-пакетов приложения закреплены в `requirements.lock` для Linux и Python 3.12.
Для обновления разрешите зависимости из `requirements.txt` без строки `-c` в чистом окружении,
выгрузите версии через `python -m pip freeze`, проверьте diff, `pip check`, сборку и тесты.
Тестовые инструменты и базовые образы обновляются отдельно.

## 8. Обновление

```bash
# 1. Бэкап
docker compose -f docker-compose.prod.yml exec db \
  pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" > backup-$(date +%F).sql
tar -czf media-$(date +%F).tar.gz -C /path/to/media .

# 2. Собрать и загрузить новый образ
docker build -t messenger-backend:latest .
# ... rsync / docker load ...

# 3. Применить миграции
docker compose -f docker-compose.prod.yml exec app python -m alembic upgrade head

# 4. Перезапустить
docker compose -f docker-compose.prod.yml up -d app

# 5. Проверить
bash deploy/check-ready.sh
docker compose -f docker-compose.prod.yml logs --tail=100 app
```

Порядок «сначала миграции, потом новый код» может быть небезопасен, если миграция несовместима со старым кодом. Для zero-downtime обновлений нужна обратная совместимость миграций или blue/green-схема; в текущем проекте она не реализована.

Откат образа возможен, откат миграции — не всегда: `08_drop_old_tables` имеет пустой `downgrade()`, `11_drop_nonce_tag` удаляет колонки. Проверяйте откат на копии БД.

## 9. Бэкапы и восстановление

### Что бэкапить

| Данные | Как | Как часто |
|---|---|---|
| PostgreSQL | `pg_dump` | Ежедневно |
| Медиа | `tar`/`rsync` каталога `MEDIA_DIR` | Ежедневно |
| `.env`, `.jwt-secret`, `.crypto-key` | Защищённая копия | При изменении |
| Redis | Не обязательно: сессии и presence эфемерны | — |

Без `CRYPTO_KEY` бэкап БД не расшифровывается. Храните ключ отдельно от бэкапа, но с доступом для восстановления.

### Восстановление

1. Остановить `app`.
2. Развернуть PostgreSQL из дампа.
3. Восстановить каталог медиа.
4. Проверить, что `CRYPTO_KEY` совпадает с ключом, которым шифровалась восстановленная история.
5. Запустить `db`, `redis`, затем `app`.
6. Проверить `/health/ready`, вход и открытие чата.

## 10. Мониторинг

- `docker compose -f docker-compose.prod.yml ps` — состояние сервисов.
- `docker compose ... logs -f app` — ошибки приложения.
- `df -h` и `du -sh <media>` — диск и медиа.
- `docker compose ... exec db pg_isready` — PostgreSQL.
- `docker compose ... exec redis redis-cli ping` — Redis.
- `GET /health/live` проверяет процесс. `GET /health/ready` проверяет версию схемы, чтение истории, Redis и права на каталог медиа. При ошибке возвращает HTTP 503. Используйте локальный порт API.

Рекомендуется добавить:

- алерт на заполнение диска;
- алерт на рост очереди ошибок в логах;
- мониторинг размера медиа.

## 11. Чек-лист перед публичным запуском

- [ ] HTTPS и перенаправление с HTTP.
- [ ] `COOKIE_SECURE=true`.
- [ ] Сильные `POSTGRES_PASSWORD`, `JWT_SECRET`, `CRYPTO_KEY`.
- [ ] `CRYPTO_KEY` сохранён в защищённом месте.
- [ ] PostgreSQL и Redis не опубликованы наружу.
- [ ] Nginx отдаёт SPA и проксирует API/WS/медиа.
- [ ] `client_max_body_size` больше лимита загрузки.
- [ ] Настроено доверие к прокси для rate limit (`FORWARDED_ALLOW_IPS`).
- [ ] Добавлены заголовки безопасности (CSP, HSTS, X-Frame-Options, Referrer-Policy).
- [ ] `/docs` ограничен или отключён.
- [ ] Настроены бэкапы и проверено восстановление.
- [ ] Проверена авторизация удаления стикеров (см. SECURITY.md).
- [ ] Обновлены зависимости и проверена сборка.

## 12. Известные ограничения deployment-assets

- `deploy.sh` использует `docker-compose` v1 и рассчитан на конкретную схему сервера.
- `deploy/nginx_vps.conf` не раздаёт SPA.
- Корневой deploy.sh не запускает миграции.
- Нет CORS: frontend и API должны быть на одном origin.
- Медиа — один локальный том; для нескольких хостов нужна общая ФС или S3.
- `frontend/.env.production` по умолчанию пуст: клиент использует origin страницы. Для отдельного API задайте `VITE_API_URL`.
- В корне лежат пустые `package.json`/`package-lock.json` — артефакт, не используемый проектом.
