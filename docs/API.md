# HTTP API и WebSocket

Публичный API v1 доступен через `/api/v1`. Swagger UI: `/api/v1/docs`, спецификация: `/api/v1/openapi.json`. Старые `/docs` и `/openapi.json` сохранены для совместимости. Swagger UI и ReDoc берут JS/CSS из локальных ассетов `/docs/assets/`, включая v1-префикс; CDN и Google Fonts не нужны.

## 1. Соглашения

- Base URL для новых клиентов — `https://messenger.example.com/api/v1`. Пути endpoints в этом документе относительны к Base URL; например, `POST /auth/login` означает `POST /api/v1/auth/login`. Старые пути от корня остаются на время миграции существующего клиента.
- Пути медиа, возвращённые сервером, стабильны (например, `/media/...`). Для приватного файла клиент использует Base URL API + путь, то есть `/api/v1/media/...`, с Bearer; полученный Blob отображает в UI. Публичные `/media/emojis/...` можно использовать как origin-relative URL без токена.
- WebSocket v1: `/api/v1/ws`; выдача тикета — `/api/v1/auth/ws/ticket`. Health-проверки эксплуатации остаются на `/health/live` и `/health/ready`.
- Формат — JSON, кроме загрузки файлов (`multipart/form-data`) и бинарной отдачи медиа. OpenAPI описывает типизированные успешные ответы HTTP API, включая чаты, историю, дельты синхронизации, отправку/повтор сообщения, реакции и участников. Сохраняется различие между отсутствующим полем и явным `null`.
- Авторизация — `Authorization: Bearer <access_token>` для всех закрытых endpoints.
- Refresh-токен передаётся в HttpOnly cookie `refresh_token` с `Path=/api/v1/auth` (у прежнего API — `/auth`). Используйте один Base URL для входа, refresh и выхода; переход на v1 требует нового входа.
- Ошибки HTTP v1 содержат стабильный `error.code`, человекочитаемый `error.message` и совместимый `detail` (подробнее ниже). Legacy HTTP сохраняет формат `{"detail": "..."}`.
- Даты — ISO 8601, ID — целые числа.
- Изменяющие операции требуют членства в чате; проверка выполняется на стороне сервиса.

### Совместимость и пагинация

- В пределах v1 не удаляем поля, не меняем их типы/смысл и не превращаем необязательные параметры в обязательные. Дополнительные поля, endpoints и типы событий допустимы; клиент должен игнорировать неизвестные поля и события. Несовместимое изменение требует новой версии API и периода совместимости. Legacy поддерживается до объявленной миграции, без внезапного удаления.
- История и галерея используют `cursor` (исключительная граница по ID, порядок от новых к старым); передавайте `next_cursor` следующему запросу до `null`. `limit` — от 1 до 100, по умолчанию 50 для истории и 100 для галереи.
- `/changes` использует версию доставки, не ID сообщения: `after` исключается, `through` включается, `limit` от 1 до 100 (50 по умолчанию). При `has_more=true` повторяйте с возвращённым `sync_cursor` как `after` и тем же `through`. `limit` ограничивает число записей изменений, включая удаления; не число только видимых сообщений.

### Обработка ошибок v1

При ответе HTTP 4xx/5xx, сформированном приложением API v1, клиент получает, например:

```json
{
  "error": {"code": "not_found", "message": "Message not found"},
  "detail": "Message not found"
}
```

Стабильный машиночитаемый идентификатор — `error.code`; сообщение может меняться или локализоваться. HTTP status и стандартные заголовки (например, `WWW-Authenticate`, `Allow`, `Retry-After`) сохраняются. Не обрабатывайте ошибки сравнением человекочитаемого текста. Для совместимости `detail` сохраняет строку или список полевых ошибок.

| HTTP | `error.code` |
|---|---|
| 400 | `bad_request` |
| 401 | `unauthenticated` |
| 403 | `forbidden` |
| 404 | `not_found` |
| 405 | `method_not_allowed` |
| 409 | `conflict` |
| 410 | `gone` |
| 413 | `payload_too_large` |
| 415 | `unsupported_media_type` |
| 422 | `validation_error` |
| 429 | `rate_limited` |
| 500 | `internal_error` |
| 503 | `service_unavailable` |
| 507 | `insufficient_storage` |
| Другой HTTP-статус | `http_error` |

Пример ошибки валидации (422):

```json
{
  "error": {"code": "validation_error", "message": "Request validation failed"},
  "detail": [{"loc": ["body", "username"], "msg": "Field required", "type": "missing"}]
}
```

Сырые значения полей (`input`), контекст валидатора (`ctx`) и внутренние traceback не отдаются. Ошибки Nginx (например, прокси-лимит размера файла или недоступный upstream) и закрытие WebSocket не обязаны иметь JSON-формат; клиенту нужно учитывать HTTP-статус и сетевые ошибки. Контракт v1 для успешных ответов не менялся.

## 2. Аутентификация

### `POST /auth/register`

Регистрация по одноразовому инвайту.

```json
{
  "username": "alice",
  "password": "secret123",
  "invite_code": "Ab12Cd34"
}
```

Ответ `200`:

```json
{
  "access_token": "<jwt>",
  "token_type": "bearer"
}
```

Одновременно устанавливается refresh-cookie. Ошибки: `400` — неверный или использованный инвайт, `409` — имя занято, `422` — валидация.

### `POST /auth/login`

```json
{
  "username": "alice",
  "password": "secret123"
}
```

Ответ `200` — тот же формат. Ошибки: `401` — неверные учётные данные, `429` — превышен лимит 5 попыток за 60 секунд на IP.

### `POST /auth/refresh`

Тело пустое, используется cookie `refresh_token`. Ответ `200` — новый `access_token` с тем же `sid`. Ошибки: `401` — нет cookie, токен недействителен или отозван.

### `POST /auth/logout`

Тело пустое. Отзывает refresh-сессию, публикует `revoke` для WS и очищает cookie. Ответ `204`.

### `POST /auth/change-password`

```json
{
  "old_password": "secret123",
  "new_password": "newsecret123"
}
```

Ответ `204`. Отзывает все сессии пользователя. Ошибки: `400` — неверный текущий пароль, `422` — длина/кодировка.

### `POST /auth/invite`

Только администратор. Ответ `200`:

```json
{ "code": "Ab12Cd34" }
```

### `POST /auth/ws/ticket`

Требует Bearer. Ответ `200`:

```json
{ "ticket": "<32 hex>" }
```

Тикет одноразовый, живёт 30 секунд и привязан к `sid` текущей сессии.

## 3. Пользователи

### `GET /users/me`

```json
{
  "id": 1,
  "username": "alice",
  "last_seen": "2026-12-23T15:00:00Z",
  "avatar_url": "/media/avatars/users/...jpg",
  "avatar_id": 10,
  "is_admin": false,
  "status": "работаю"
}
```

### `PATCH /users/me`

```json
{
  "username": "alice",
  "status": "новый статус"
}
```

Ответ — объект как в `GET /users/me`. Имя администратора зарезервировано: попытка занять его или сменить имя админа возвращает `403`. `409` — имя занято.

### `GET /users/search?q=<строка>`

Поиск по подстроке имени (без учёта регистра), исключая себя и заблокированные связи. Ответ — массив:

```json
[
  { "id": 2, "username": "bob", "avatar_url": null }
]
```

### `DELETE /users/me`

Ответ `204`. Удаляет аккаунт и связанные данные CASCADE; файлы удаляются после commit.

### Аватары

| Метод | Путь | Ответ |
|---|---|---|
| `POST` | `/users/me/avatar` | `201 {id, url, size}` |
| `GET` | `/users/me/avatar` | `{id, url, created_at}` или `404` |
| `GET` | `/users/me/avatar/history` | массив `{id, url, created_at}` |
| `DELETE` | `/users/me/avatar/{avatar_id}` | `204` |
| `GET` | `/users/{user_id}/avatar` | `{id, url, created_at}` или `404` |

## 4. Контакты

### `GET /contacts`

Ответ — массив:

```json
[
  {
    "id": 5,
    "contact_user_id": 2,
    "avatar_url": null,
    "username": "bob",
    "status": "accepted",
    "has_unread": false,
    "is_online": true,
    "last_message": null
  }
]
```

### `POST /contacts`

```json
{ "username": "bob" }
```

Ответ `201 {id, contact_user_id, username}`. Ошибки: `404` — пользователь не найден, `400` — добавление себя, `409` — уже контакт.

### `DELETE /contacts/{contact_user_id}`

Ответ `204`. Удаляет пару в обе стороны. `403`, если обратная сторона заблокировала контакт.

### `POST /contacts/{contact_user_id}/block` и `/unblock`

Ответ `204`. Блокировка меняет статус только своей строки.

## 5. Чаты

### `POST /chats/direct`

```json
{ "user_id": 2 }
```

Ответ `201 {id, type, created_at}`. Если личный чат уже существует, возвращается он.

### `POST /chats/group`

```json
{
  "name": "Команда",
  "member_ids": [2, 3]
}
```

Ответ `201 {id, type, name, created_at}`. Создатель становится админом. `404`, если один из участников не существует.

### `GET /chats/`

```json
{
  "chats": [
    {
      "id": 7,
      "type": "direct",
      "name": "bob",
      "avatar_url": null,
      "last_message": "привет",
      "last_message_id": 100,
      "last_sender_id": 2,
      "last_incoming_id": 100,
      "read_through": 99,
      "peer_read_through": 98,
      "last_msg_media_id": null,
      "updated_at": "2026-12-23T15:00:00Z",
      "is_online": true,
      "has_unread": false,
      "other_user_id": 2,
      "contact_status": "accepted",
      "status": "онлайн"
    }
  ]
}
```

Для групп `other_user_id` равен `null`, peer-поля и контактные поля отсутствуют. `peer_read_through` доступен только при взаимном контакте, `has_unread` считается по `read_through`.

### `DELETE /chats/{chat_id}`

Ответ `204`. Группу удаляет только админ, личный чат — любой участник.

### `GET /chats/{chat_id}/media?cursor=<id>&limit=<n>`

Галерея изображений чата. Ответ:

```json
{
  "media": [{ "id": 100, "url": "/media/2026/12/23/...jpg" }],
  "next_cursor": null
}
```

Страница — до 100 элементов (100 по умолчанию).

### Аватары групп

| Метод | Путь | Ответ |
|---|---|---|
| `POST` | `/chats/{chat_id}/avatar` | `201 {id, url, size}` (только админ группы) |
| `GET` | `/chats/{chat_id}/avatar` | `{id, url, created_at}` или `404` |
| `GET` | `/chats/{chat_id}/avatar/history` | массив `{id, url, created_at}` |
| `DELETE` | `/chats/{chat_id}/avatar/{avatar_id}` | `204` (только админ) |

## 6. Сообщения

### `GET /chats/{chat_id}/messages?cursor=<id>&mark_read=<bool>&limit=<n>&scope=all|timeline>`

История по 50 сообщений по умолчанию, начиная с новых. `scope=all` (значение по умолчанию) сохраняет прежнюю полную историю, включая ответы в тредах. `scope=timeline` возвращает только верхнеуровневые сообщения. `cursor` — ID сообщения, старше которого нужны данные. `mark_read=true` по умолчанию помечает первую страницу прочитанной (legacy-режим); клиент обычно передаёт `false` и вызывает `/read` явно.

```json
{
  "messages": [
    {
      "id": 100,
      "change_version": 1234,
      "sender_id": 2,
      "sender_username": "bob",
      "content": "привет",
      "created_at": "2026-12-23T15:00:00Z",
      "reactions": [{ "emoji": "👍", "user_id": 1 }],
      "reply_to": null,
      "media_url": null
    }
  ],
  "next_cursor": 50,
  "sync_cursor": 1234
}
```

`sync_cursor` — последняя версия доставки на момент запроса; используется для `/changes`.

### `GET /chats/{chat_id}/changes?after=<version>&through=<version>&limit=<n>`

Изменения после `after`. `through` — верхняя граница; если не задана, используется текущая голова.

```json
{
  "messages": [],
  "deleted_ids": [90],
  "sync_cursor": 1240,
  "through": 1240,
  "has_more": false
}
```

`409` — позиция устарела (`after` больше головы или `through` вне диапазона); клиенту нужно перечитать историю.

### `POST /chats/{chat_id}/read`

```json
{ "message_id": 100 }
```

```json
{ "has_unread": false, "read_through": 100 }
```

### `POST /chats/{chat_id}/messages`

```json
{
  "client_id": "550e8400-e29b-41d4-a716-446655440000",
  "content": "привет",
  "media_id": null,
  "reply_to_id": 90
}
```

Хотя бы одно из `content` / `media_id` обязательно. Ответ `201`:

```json
{
  "id": 101,
  "chat_id": 7,
  "client_id": "550e8400-e29b-41d4-a716-446655440000",
  "change_version": 1235,
  "sender_id": 1,
  "content": "привет",
  "created_at": "2026-12-23T15:01:00Z",
  "reply_to_id": 90,
  "reply_to": {
    "id": 90,
    "sender_id": 2,
    "sender_username": "bob",
    "content": "оригинал",
    "media_url": null
  },
  "reactions": [],
  "media_url": null
}
```

При идемпотентном повторе сервер возвращает то же сообщение с `deduplicated: true` и `sender_username` (может быть `null`). Для новой отправки эти поля отсутствуют; история и `/changes` всегда включают `sender_username`, но не включают `chat_id` или `client_id`.

Ошибки: `403` — не участник/нет контакта/блокировка, `404` — чат, медиа или reply не найдены, `409` — тот же `client_id` уже сохранён с другим содержимым, `410` — повтор после удаления сообщения. Лимит размера медиа (`413`) проверяется при загрузке файла, а не при отправке сообщения.

### `DELETE /chats/{chat_id}/messages/{message_id}`

Ответ `204`. Удалять может только автор; повторное удаление идемпотентно.

### `PUT /chats/{chat_id}/messages/{message_id}`

```json
{ "new_content": "исправленный текст" }
```

Ответ `200 {"ok": true}`. Редактировать может только автор.

## 7. Участники групп

### `GET /chats/{chat_id}/members`

```json
{
  "members": [
    { "id": 1, "avatar_url": null, "username": "alice", "role": "admin" }
  ]
}
```

### `POST /chats/{chat_id}/members`

```json
{ "user_id": 3 }
```

Ответ `201` с JSON `null`. Только админ группы. `409` — уже участник, `404` — пользователь не найден.

### `DELETE /chats/{chat_id}/members/{user_id}`

Ответ `204`. Админ может удалить другого участника; пользователь может покинуть группу сам. Админ не может покинуть группу (`409`). Для личного чата — `400`.

## 8. Реакции

### `POST /chats/{chat_id}/messages/{message_id}/reactions`

```json
{ "emoji": "👍" }
```

Ответ `201 {"ok": true}`. Для кастомного стикера передаётся `:shortcode:`. Повторная реакция идемпотентна.

### `DELETE /chats/{chat_id}/messages/{message_id}/reactions/{emoji}`

Ответ `204`.

## 9. Медиа

### `POST /media/upload`

`multipart/form-data`, поле `file`. Ответ `200`:

```json
{
  "id": 55,
  "url": "/media/2026/12/23/abc...jpg",
  "original_name": "photo.jpg",
  "size": 123456
}
```

Ошибки: `413` — превышен `MEDIA_MAX_UPLOAD_MB`, `415` — не изображение, `400` — повреждённый файл.

### `GET /media/{path}`

Отдаёт файл. Требует Bearer, кроме `/media/emojis/*`, которые раздаются статически и публично. Правила доступа:

| Путь | Кто может получить |
|---|---|
| `/media/YYYY/MM/DD/...` | Участник чата, где сообщение не удалено; либо загрузчик, если файл ещё не привязан |
| `/media/avatars/users/...` | Владелец — любую аватарку; любой авторизованный — только текущую аватарку |
| `/media/avatars/chats/...` | Участник чата |
| `/media/emojis/...` | Все, авторизация не требуется |

Ответ защищённого файла: `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`.

## 10. Кастомные стикеры

### `GET /emojis/`

```json
{
  "emojis": [
    { "id": 1, "shortcode": "cat_dance", "url": "/media/emojis/cat_dance_ab12cd34.gif" }
  ]
}
```

### `GET /emojis/{shortcode}.png`

Отдаёт изображение. Авторизация не требуется.

### `POST /emojis/`

`multipart/form-data`: `shortcode`, `file`. Ответ `201 {id, shortcode, url}`. Лимит 512 КБ, формат PNG/GIF/WebP/JPEG, shortcode — буквы, цифры и `_`, до 30 символов.

### `DELETE /emojis/{emoji_id}`

Ответ `204`. В текущей реализации удалять может любой авторизованный пользователь (см. [SECURITY.md](SECURITY.md)).

## 11. Администрирование

### `GET /admin/media-settings`

```json
{
  "quality": 55,
  "max_size": 1024,
  "colors": 64,
  "ttl_days": 365,
  "max_upload_mb": 20
}
```

### `PATCH /admin/media-settings`

```json
{ "quality": 70, "max_size": 1280, "colors": 96 }
```

Ответ `204`. Значения сохраняются в Redis и применяются к новым загрузкам без перезапуска. Диапазоны: `quality` 1–95, `max_size` 64–4096, `colors` 8–256.

## 12. WebSocket

### Подключение

1. `POST /auth/ws/ticket` с Bearer → `ticket`.
2. `wss://<host>/api/v1/ws?ticket=<ticket>` (legacy: `/ws`).
3. Сервер атомарно забирает тикет (`GETDEL`), проверяет `session_active` и принимает соединение.
4. При невалидном тикете или отозванной сессии сервер отклоняет handshake (обычно HTTP 403; код закрытия `1008` на уровне WebSocket).

### Heartbeat

Клиент отправляет текстовый кадр `ping:sync` каждые 20 секунд. Сервер отвечает:

```json
{ "type": "pong" }
```

Сервер разрывает соединение, если не получает кадров 35 секунд. Клиент считает соединение потерянным, если `pong` не пришёл за 10 секунд.

### События сервера

Машиночитаемый JSON Schema 2020-12: `GET /ws/schema.json` (публичный, без токена); `/api/v1/ws/schema.json` для v1. OpenAPI описывает HTTP, эта отдельная схема описывает текущие JSON-кадры от сервера. Клиент отправляет только текстовый heartbeat; JSON-команды изменений выполняются через HTTP.

| `type` | Поля | Назначение |
|---|---|---|
| `new_message` | `id`, `chat_id`, `sender_id`, `sender_username`, `content`, `created_at`, `media_url`; live: `change_version`, `reply_to`; replay: `replay: true` | Новое сообщение |
| `thread_updated` | `chat_id`, `root_id`, `reply_count`, `change_version` | Изменение количества ответов треда |
| `message_edited` | `change_version`, `chat_id`, `message_id`, `content` | Редактирование |
| `message_deleted` | `chat_id`, `message_id` | Удаление |
| `reaction_update` | `change_version`, `chat_id`, `message_id`, `reactions[]` | Изменение реакций |
| `chat_read` | `chat_id`, `message_id` | Собственная позиция прочтения |
| `messages_read` | `chat_id`, `message_id` | Собеседник прочитал до сообщения |
| `group_member_added` | `chat_id`, `chat_name` | Добавление в группу |
| `member_removed` | `chat_id`, `chat_name` | Удаление из группы |
| `chat_deleted` | `chat_id` | Удаление чата |
| `user_online` / `user_offline` | `user_id` | Presence контакта |
| `contacts_online` | `user_ids[]` | Список онлайн-контактов при подключении |
| `profile_updated` | `user_id` | Обновление профиля |
| `chat_updated` | `chat_id` | Обновление аватара группы |
| `resync_required` | — | Переподключение Pub/Sub, нужна синхронизация |
| `pong` | — | Ответ на heartbeat |

Отзыв сессии закрывает сокет сервером; `revoke` — внутреннее сообщение Redis, а не публичный кадр. Прямой `pong` приходит только на тот сокет, который отправил heartbeat. `contacts_online` может прийти и при очередном heartbeat, включая пустой список.

`replay: true` означает сообщение из offline-inbox, а не свежую публикацию. Replay не содержит `change_version` и `reply_to`, но включает `thread_root_id` для ответов в треде; полные данные нужно получать по HTTP. Клиент игнорирует replay, если уже знает `sync_cursor`, и полагается на `/changes`.

### Offline-inbox

Если получатель офлайн, `new_message` сохраняется в `ws:pending:{user_id}` (до 50 ID, TTL 5 минут). При подключении сервер выбирает сообщения из БД, повторно проверяет членство и удаление, затем отправляет с `replay: true`.

### Повторная синхронизация

При переподключении Pub/Sub слушатель рассылает `resync_required`. Клиент вызывает `sync.refresh()`: перезагружает список чатов и выполняет `/changes` от `sync_cursor`. Если позиция устарела (`409`), клиент делает полный снимок истории.

## 13. Треды

Тред не равен обычной цитате `reply_to_id`. Ответ в треде — обычное сообщение того же чата с дополнительным неизменяемым `thread_root_id`. Все ACL, вложения, реакции, доставка, идемпотентность и удаления повторно используют существующие правила чата. Вложение не становится публичным. Новые треды открываются только от существующего верхнеуровневого сообщения в том же чате; вложенных тредов нет. Корневая привязка сохраняется, даже если исходное сообщение или его автор удалены, поэтому ответы других участников не пропадают.

```json
{"content":"Ответ в треде","client_id":"550e8400-e29b-41d4-a716-446655440000","thread_root_id":100}
```

Отправка — `POST /chats/{chat_id}/messages`, как у обычного сообщения. `thread_root_id` входит в идемпотентный запрос: повтор с тем же `client_id` и другим корнем вернёт `409`. Отдельное `reply_to_id` остаётся цитатой. Для ответа в треде HTTP и WebSocket дополнительно возвращают `thread_root_id`, для корневого сообщения существующего треда — `thread_reply_count` (может быть 0). Старые сообщения не получают новые поля автоматически.

| Метод | Путь | Результат |
|---|---|---|
| `GET` | `/chats/{chat_id}/threads/?cursor=<root_id>&limit=<n>` | `{threads:[{root_id,root,last_reply,reply_count}],next_cursor}`, только треды с живыми ответами; `root` может быть `null` |
| `GET` | `/chats/{chat_id}/threads/{root_id}/messages?cursor=<id>&limit=<n>` | `{root_id,root,messages,next_cursor,reply_count}`, ответы от новых к старым; `root:null`, если исходное сообщение удалено |

Оба endpoints требуют членства; корень из другого чата недоступен. `root` может быть обычным сообщением ещё без ответов. `limit` 1–100, по умолчанию 50. Чтение треда не изменяет позицию прочтения автоматически; текущая позиция `/read` остаётся общей для чата. `scope=timeline` у истории исключает ответы; `/changes` и WebSocket сохраняют все сообщения с новой метаинформацией, поэтому клиент может разделить ленту и ответы без потери синхронизации. По изменению количества ответов приходит `thread_updated`; верхнеуровневое сообщение также получает новую версию доставки, чтобы счётчик восстановился через `/changes`.

## 14. Каналы

Канал использует тот же `chat_id` и ACL членства, что и групповой чат. В `/chats/` канал сохраняет `type: "group"` и дополнительно содержит `channel: {slug, visibility, description}`. Прежняя группа не имеет поля `channel`. Сообщения, история, реакции, вложения, список участников и WebSocket используют прежние endpoints `/chats/{id}/...` и требуют членства даже в публичном канале. Публичность означает возможность увидеть описание и вступить самостоятельно, а не публичную историю или доступ к медиа.

| Метод | Путь | Результат |
|---|---|---|
| `GET` | `/channels/?cursor=<id>&limit=<n>` | `{channels: [...], next_cursor: null или ID}`; публичные каналы и приватные, где вы участник |
| `POST` | `/channels/` | `201`, создание канала, создатель — владелец и администратор |
| `GET` | `/channels/{id}` | Метаданные доступного канала; скрытый приватный канал — `404` |
| `POST` | `/channels/{id}/join` | Вступление в публичный канал, идемпотентно; скрытый приватный — `404` |
| `DELETE` | `/channels/{id}/membership` | `204`, выход; владелец сначала передаёт владение или удаляет канал (`409`) |
| `PATCH` | `/channels/{id}/ownership` | `{user_id}`; только владелец может передать владение существующему участнику |

Создание:

```json
{"name":"Инженеры","slug":"engineering","visibility":"public","description":"Командный канал"}
```

Ответ (и элемент списка):

```json
{"id":42,"name":"Инженеры","slug":"engineering","visibility":"public","description":"Командный канал","created_at":"2026-12-25T09:00:00+00:00","role":"admin"}
```

`role`: `admin` (владелец), `member`, `null` (публичный канал, в который ещё не вступили). `slug` — нижний ASCII, 3–64 символа, цифры и дефисы внутри; уникален только среди публичных каналов (`409` при конфликте). Приватные имена могут повторяться, чтобы попытка создания публичного канала не раскрывала существование скрытого. Параметры `cursor` и `limit` соблюдают общую политику пагинации: 50 по умолчанию, 1–100, descending ID. Приватный канал приглашает участников через `POST /chats/{id}/members` (только администратор); удаление и остальные операции также используют ACL групп. Перед удалением аккаунта владелец должен передать владение или удалить свои каналы. После передачи бывший владелец становится обычным участником. Видимость и slug на этом этапе неизменяемы.

## 15. Упоминания

Участника можно упомянуть текстом `@username` (с учётом регистра) или `@{Имя с пробелами}`. Сервер сопоставляет только текущих участников того же чата, исключает отправителя; email, URL, код-блоки и inline-код не создают упоминаний. `@all` не имеет специального массового действия. В одном сообщении не более 100 разрешённых упоминаний. Старые сообщения не индексируются задним числом.

При отправке сохраняются ID и написание имени пользователя на момент упоминания; после переименования редактирование остального текста не переключает сохранившееся упоминание на другого пользователя с прежним именем. Удалённые при редактировании токены исчезают из списка. Идентификаторы возвращаются как опциональное `mentions: [{user_id, username}]` в истории, ответе отправки, `/changes` и `new_message`/replay. `message_edited` при изменении упоминаний содержит `mentions` (включая пустой список) и `new_mention_user_ids` для новых уведомлений. Повтор идемпотентной отправки не генерирует новое уведомление.

| Метод | Путь | Результат |
|---|---|---|
| `GET` | `/chats/{id}/mentionable?q=<строка>&limit=<n>` | Массив `{user_id,username,token}` только других текущих участников; `limit` 1–50, по умолчанию 20 |
| `GET` | `/mentions/?cursor=<message_id>&limit=<n>` | `{mentions: [{message_id,chat_id,chat_name,sender_id,sender_username,content_preview,created_at,thread_root_id,read}],next_cursor}`; текущие доступные сообщения, содержащие упоминание пользователя |

Список учитывает членство при каждом запросе: после выхода из приватного канала его упоминания перестают показываться. Удалённые сообщения скрыты. `read` основан на общей позиции `/read` данного чата, включая треды. Пагинация 1–100, default 50.

## 16. Коды ошибок

| Код | Когда |
|---|---|
| `400` | Некорректный запрос, неверный инвайт, самоконтакт |
| `401` | Нет/неверен токен, refresh отозван |
| `403` | Нет прав: не участник, не админ, блокировка |
| `404` | Ресурс не найден или недоступен |
| `409` | Конфликт: имя занято, уже участник, идемпотентность с другим содержимым |
| `410` | Повторная отправка после удаления сообщения |
| `413` | Файл слишком большой |
| `415` | Неподдерживаемый тип файла |
| `422` | Ошибка валидации Pydantic |
| `429` | Превышен rate limit входа |
