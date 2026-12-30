# Модель данных

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/DATA_MODEL.md) ([локально](en/DATA_MODEL.md)) · **Русский**

Схема `48_rich_message_content` (rich-v1, записи по умолчанию выключены). Источник истины — PostgreSQL 19.0. Redis хранит временные и служебные данные: сессии, presence, Pub/Sub, offline-inbox, настройки медиа, групповые позиции чтения и статусы профилей. Постоянные личные резервные коды с 0.9.48 хранятся в PostgreSQL в виде дайджестов.

## 1. ER-диаграмма (основные связи)

```mermaid
erDiagram
    users ||--o{ recovery_codes : "user_id"
    users ||--o{ contacts : "user_id / contact_user_id"
    users ||--o{ chat_members : "user_id"
    chats ||--o{ chat_members : "chat_id"
    chats ||--o{ chat_messages : "chat_id"
    chats ||--o| channels : "chat_id"
    users ||--o{ channels : "owner_id"
    chats ||--o{ message_threads : "chat_id"
    message_threads ||--o{ chat_messages : "thread_root_id"
    chat_messages ||--o{ message_mentions : "message_id"
    users ||--o{ message_mentions : "user_id"
    users ||--o{ custom_emojis : "uploader_id"
    users ||--o{ chat_messages : "sender_id"
    chat_messages ||--o{ chat_message_reactions : "message_id"
    chat_messages ||--o{ chat_messages : "reply_to_id"
    media_files ||--o{ chat_messages : "media_id"
    media_blobs o|--o{ media_files : "blob_id"
    users ||--o{ media_files : "uploader_id"
    users ||--o{ user_avatars : "user_id"
    chats ||--o{ chat_avatars : "chat_id"
    users ||--o{ invite_codes : "created_by / used_by"
    chats ||--o{ message_delivery : "chat_id"
    custom_emojis ||--o{ chat_message_reactions : "custom_emoji_id"
```

## 2. Таблицы

### `users`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | Идентификатор |
| `username` | varchar(64) | UNIQUE, INDEX | Логин |
| `password_hash_mfa` | varchar(256) | NOT NULL | bcrypt, ORM password_hash |
| `auth_epoch` | bigint | NOT NULL, >=0 | поколение credential changes |
| `factor_session_epoch` | bigint | NOT NULL, >=0 | постоянная версия всех сеансов аккаунта (историческое имя; JWT factor_epoch) |
| `last_seen` | timestamptz | NOT NULL, default `now()`, on update | Устаревший timestamp обновления профиля |
| `last_activity_at` | timestamptz | nullable | Реальное последнее присутствие, без выдуманной истории |
| `show_last_seen` | boolean | NOT NULL, default true | Личная настройка показа последнего присутствия |
| `notification_level` | varchar(8) | nullable, CHECK all/mentions/off | Личная настройка уведомлений, null до явного выбора или импорта |
| `dnd_until` | timestamptz | nullable | Личный UTC-срок временного DND, без изменения доставки |
| `dnd_schedule_start`, `dnd_schedule_end` | smallint | nullable | Минуты локального дня, 0–1439, различны |
| `dnd_schedule_timezone` | varchar(64) | nullable | Проверенный IANA-пояс; все три поля заданы или все NULL |
| `is_active` | boolean | NOT NULL, default true | Аккаунт может входить и пользоваться API |
| `deactivated_at` | timestamptz | nullable, CHECK состояния | Дата текущей деактивации |
| `is_admin` | boolean | NOT NULL, default false, CHECK активного аккаунта | Дополнительный серверный администратор; основной определяется ADMIN_USERNAME |
| `is_bot_mfa` (ORM is_bot) | boolean | NOT NULL, default false, CHECK не одновременно admin | Машинная учётная запись |
| `recovery_requested_at` | timestamptz | nullable | Последняя выдача временного кода восстановления, видна только владельцу |
| `recovery_used_at` | timestamptz | nullable | Последнее успешное восстановление пароля, видно только владельцу |

При удалении пользователя CASCADE удаляет его сообщения, реакции, контакты, членство в чатах и инвайты. Сообщения не анонимизируются, а удаляются физически. Административная деактивация (0.9.32) не удаляет строки, сообщения, файлы или членство; это отдельная операция, не DELETE аккаунта.

### `recovery_codes` (0.9.48)

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `user_id` | integer | FK `users.id` CASCADE, часть PK | Владелец личного кода |
| `digest` | varchar(64) | часть составного PK | SHA-256 исходного случайного кода; исходное значение не хранится |
| `expires_at` | timestamptz | NOT NULL | Время истечения |

Составной PK (`user_id`, `digest`). Пять кодов выпускаются на год одной пачкой после повторной аутентификации активного человека (кроме основного администратора). Выпуск/отзыв/погашение сериализуются блокировкой строки пользователя. Повторный выпуск заменяет набор; успешное погашение одного аннулирует всю пачку и сеансы. Смена пароля, роли или активности также аннулирует коды. Исходные секреты никогда не сохраняются в таблице; они выдаются один раз. Штатное восстановление **новой копии** удаляет все личные резервные коды до запуска API; исходная установка и обычное обновление их сохраняют. См. [SECURITY.md](SECURITY.md).

### `contacts`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `user_id` | integer | FK `users.id` CASCADE, INDEX | Владелец записи |
| `contact_user_id` | integer | FK `users.id` CASCADE, INDEX | Контакт |
| `has_unread` | boolean | NOT NULL, default false | Флаг непрочитанного в личном чате |
| `status` | enum `contact_status` | NOT NULL, default `pending` | `pending`, `accepted`, `blocked` |

`UNIQUE (user_id, contact_user_id)` защищает от дублей при гонке. Пара хранится двумя строками; изменения пары сериализуются advisory lock.

### `invite_codes`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `code` | varchar(16) | UNIQUE, INDEX, NOT NULL | Одноразовый код |
| `created_by` | integer | FK `users.id` CASCADE | Админ |
| `used_by` | integer | FK `users.id` CASCADE, nullable | Кто использовал |
| `used_at` | timestamptz | nullable | Когда использован |
| `created_at` | timestamptz | nullable, default now | Дата создания, для старых строк неизвестна |
| `expires_at` | timestamptz | nullable | Срок действия; для старых кодов может отсутствовать |
| `revoked_at` | timestamptz | nullable | Отзыв неиспользованного кода |

Новые коды действуют 7 дней по умолчанию, срок задаётся администратором в диапазоне 1–720 часов. Регистрация и отзыв используют одну блокировку `SELECT ... FOR UPDATE`, срок перепроверяется после блокировки и перед созданием пользователя. Старые коды без срока не меняются автоматически.

### `chats`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `type` | enum `chat_type` | NOT NULL, default `direct` | `direct`, `group` |
| `name` | varchar(128) | nullable | Название группы |
| `created_at` | timestamptz | NOT NULL, default `now()` | |
| `created_by_id` | integer | FK `users.id` SET NULL, nullable | Создатель группы |
| `archived` | boolean | NOT NULL, default false, CHECK только group | Архив группы или канала |

Строка `chats` используется как блокировка: `SELECT ... FOR UPDATE` сериализует запись в чате.

### `channels`

| Колонка | Тип | Ограничения |
|---|---|---|
| `chat_id` | integer | PK, FK `chats.id` CASCADE |
| `owner_id` | integer | FK `users.id` RESTRICT, NOT NULL, INDEX |
| `slug` | varchar(64) | 3–64 ASCII символа, частичный UNIQUE для public |
| `visibility` | varchar(7) | public/private, NOT NULL |
| `description` | varchar(512) | NOT NULL |

Расширяет группу без замены общего ACL. Обычная группа не имеет строки в channels и остаётся закрытой.

### `user_blocks`

Составной PK (`blocker_id`, `blocked_id`), оба FK на пользователей с CASCADE,
`created_at`, запрет блокировать себя, индекс по `blocked_id`. Связь
существует независимо от контактов и чатов. Миграция 21 копирует старые
`contacts.status=blocked`; на переходном этапе старые отметки также учитываются,
чтобы обновление не открыло доступ. Откат схемы ниже 21 запрещён, если он
потеряет независимые блокировки: использовать совместимый бэкап.

### `chat_members`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `chat_id` | integer | FK `chats.id` CASCADE, NOT NULL | |
| `user_id` | integer | FK `users.id` CASCADE, NOT NULL | |
| `role` | enum `chat_role` | NOT NULL, default `member` | `admin`, `member` |
| `last_read_message_id` | integer | nullable | Позиция прочтения (миграция 14) |
| `hidden` | boolean | NOT NULL, default false | Личная видимость direct-диалога, не влияет на ACL и историю (миграция 20) |
| `favorite` | boolean | NOT NULL, default false | Личное избранное |
| `manual_unread_token` | uuid | nullable | Личная отметка непрочитанного, отдельная от позиции чтения |
| `notifications_muted` | boolean | nullable | Личное отключение уведомлений, null до явного выбора или импорта |

`UNIQUE (chat_id, user_id)`, индекс `ix_chat_members_user_id`. Позиция прочтения — число, а не FK: удаление сообщения не должно откатывать позицию.

### `chat_messages`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `chat_id` | integer | FK `chats.id` CASCADE, NOT NULL, INDEX | |
| `sender_id` | integer | FK `users.id` CASCADE, NOT NULL | |
| `content_encrypted` | text | NOT NULL | Encrypted original Markdown или server plain projection |
| `content_format` | varchar(16) | NOT NULL, default `markdown-v1` | `markdown-v1` или `rich-v1` |
| `rich_content_encrypted` | text | nullable, CHECK pair/envelope | Отдельный encrypted canonical rich-v1 doc |
| `media_id` | integer | FK `media_files.id` SET NULL, nullable | Вложение |
| `reply_to_id` | integer | FK `chat_messages.id` SET NULL, nullable | Ответ |
| `thread_root_id` | integer | nullable, составной FK с chat_id | Стабильный якорь треда |
| `created_at` | timestamptz | NOT NULL | `clock_timestamp()` при вставке |
| `updated_at` | timestamptz | nullable, on update | |
| `is_deleted` | boolean | NOT NULL, default false | Мягкое удаление |

Индекс `ix_chat_messages_chat_id`. Ответ может указывать на удалённое сообщение: при рендере цитата скрывается, но `reply_to_id` сохраняется.

Schema48 добавляет отдельное canonical rich-v1 поле без переписывания прежнего текста. `content_encrypted` для `markdown-v1` остаётся исходным зашифрованным Markdown; для `rich-v1` — зашифрованная **серверная** plain projection, используемая scalar preview/search. `rich_content_encrypted` — отдельный canonical UTF-8 doc в AES-256-GCM envelope с version prefix, fresh nonce, HKDF domain `messenger/rich-content/v1` от существующего `CRYPTO_KEY`, AAD включает ID сообщения/чата/отправителя и digest точного projection ciphertext. Rich full read проверяет canonical doc и projection equality; projection-only readers не извлекают богатый ciphertext и сохраняют прежнюю DB-row trust model.

`ck_chat_message_rich_pair` допускает только `markdown-v1`/NULL или `rich-v1`/bounded non-NULL `rv1:` envelope (44–262,188 chars); partial `ix_chat_messages_rich_id` — для проверки/скана rich строк. `guard_rich_message_write` BEFORE UPDATE блокирует downgrade rich, смену связанных ID и обновление только одного из двух ciphertext; другие поля/soft delete/reactions не затронуты. Новая отправка/редакция фиксирует оба поля в одной существующей chat-locked транзакции до публикации; style-only edit тоже вращает оба ciphertext и delivery version. CAS content revision вычисляется только сервером из identity/format/точных ciphertext, независимо от реакции; отдельного plaintext digest или сохранённого client token нет. `rich_mentions` — производные render-only offsets, не клиентский атрибут/новый источник ACL. Plaintext doc/HTML не хранятся в PostgreSQL. Downgrade 48 намеренно запрещён даже пустой базе; rollback только отдельным восстановлением соответствующего pre-migration backup с ключом, не fake stamp.

### `chat_message_reactions`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `message_id` | integer | FK `chat_messages.id` CASCADE, NOT NULL, INDEX | |
| `user_id` | integer | FK `users.id` CASCADE, NOT NULL | |
| `emoji` | varchar(32) | NOT NULL | Unicode emoji или `:shortcode:` |
| `custom_emoji_id` | integer | FK `custom_emojis.id` SET NULL, nullable | Кастомный стикер |
| `created_at` | timestamptz | NOT NULL, default `now()` | |

`UNIQUE (message_id, user_id, emoji)` делает повторную реакцию идемпотентной.

### `media_files`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `id` | integer | PK | |
| `uploader_id` | integer | FK `users.id` CASCADE, NOT NULL | Кто загрузил |
| `blob_id` | integer | FK `media_blobs.id` RESTRICT, nullable, INDEX | Физический файл; NULL у прежних вложений |
| `message_id` | integer | FK `chat_messages.id` SET NULL, nullable | Привязка к сообщению |
| `path` | varchar(512) | NOT NULL, INDEX | Закрытый API-путь `/media/YYYY/MM/DD/...` |
| `original_name` | varchar(256) | NOT NULL | Имя файла |
| `size` | integer | NOT NULL | Размер после обработки изображения или исходного файла |
| `created_at` | timestamptz | NOT NULL, default `now()` | |

`message_id` фактически не используется при проверке прав: доступ считается через членство в чате и `ChatMessage.media_id`. Поле оставлено для совместимости.

### `media_blobs` (0.9.51)

| Поле | Тип и ограничения | Назначение |
|---|---|---|
| id | integer PK | Идентификатор |
| owner_id | FK users.id SET NULL, nullable | Область дедупликации, не ACL |
| raw_sha256, profile | varchar(64) | Серверный SHA-256 исходника и хеш профиля обработки |
| raw_size, size | integer, >= 0 | Исходный и физический размер |
| output_sha256 | varchar(64) | SHA-256 сохранённых байтов |
| path | varchar(512), UNIQUE | Закрытый физический путь /media/blobs/YYYY/MM/DD/... |
| created_at | timestamptz | Время создания |

UNIQUE(owner_id, raw_sha256, profile) защищает от дублирования. Логические записи независимо авторизуются и учитываются в квоте владельца. Физический путь не является API URL. Удаление освобождает blob только без оставшихся ссылок; блокировка записи и FK RESTRICT защищают от гонки. Прежние записи остаются с NULL blob_id и исходным путём.

### `user_avatars`

| Колонка | Тип | Ограничения |
|---|---|---|
| `id` | integer | PK |
| `user_id` | integer | FK `users.id` CASCADE, INDEX |
| `path` | varchar(512) | NOT NULL |
| `original_name` | varchar(256) | NOT NULL |
| `size` | integer | NOT NULL |
| `created_at` | timestamptz | NOT NULL, default `now()` |

### `chat_avatars`

Аналогично `user_avatars`, но `chat_id` → `chats.id` CASCADE.

### `custom_emojis`

| Колонка | Тип | Ограничения |
|---|---|---|
| `id` | integer | PK |
| `shortcode` | varchar(64) | UNIQUE, NOT NULL |
| `file_location` | varchar(256) | NOT NULL |
| `uploader_id` | integer | FK `users.id` SET NULL, nullable, INDEX |
| `created_at` | timestamptz | NOT NULL, default `now()` |

### `message_delivery`

| Колонка | Тип | Ограничения | Назначение |
|---|---|---|---|
| `version` | bigserial | PK | Глобальная позиция изменения |
| `chat_id` | integer | FK `chats.id` CASCADE, NOT NULL | |
| `message_id` | integer | UNIQUE, NOT NULL | Без FK: переживает физическое удаление сообщения |
| `sender_id` | integer | nullable | Автор идемпотентного запроса |
| `client_id` | uuid | nullable | Ключ идемпотентности |

`UNIQUE (chat_id, sender_id, client_id)` — ключ повтора отправки. Индекс `(chat_id, version)` обслуживает `/changes`.

`version` — глобальная последовательность, а не счётчик внутри чата. В пределах одного чата версии монотонно возрастают, но могут идти с пропусками.

## 3. Ключи Redis

| Ключ | Тип | TTL | Назначение |
|---|---|---|---|
| `refresh:{user_id}:{jti}` | string | 30 дней | Маркер refresh-сессии, значение — версия сессии |
| `session:version:{user_id}` | string | нет | Версия сессии; меняется при `revoke_all` |
| `session:index:{uid}`, `session:meta:{uid}:{sid}`, `session:scan:{uid}` | служебные | в пределах срока refresh или отдельный TTL сканирования | Ограниченный индекс/метаданные сеансов и отметка поиска legacy |
| `password-reset:target:{uid}` | string (JSON) | 900 секунд | SHA-256 временного кода, issuer ID/epoch и отпечатки bcrypt; не исходный код |
| `password-reset:issuer-epoch:{uid}` | string | 1800 секунд | Эпоха выдачи временных кодов |
| `ws:ticket:{ticket}` | string | 30 секунд | Одноразовый WS-тикет, значение `user_id:sid` |
| `ws:online:{user_id}` | ZSET | 45 секунд | Аренды устройств: `socket_id → expiry` |
| `ws:pending:{user_id}` | LIST | 300 секунд | ID пропущенных сообщений, до 50 штук |
| `chat:reads:{chat_id}` | HASH | нет | `start` и `user_id → message_id` для групп |
| `profile:status:{user_id}` | string | нет | Текстовый статус профиля |
| `admin:media:quality` | string | нет | Переопределение качества JPEG |
| `admin:media:max_size` | string | нет | Переопределение максимальной стороны |
| `admin:media:colors` | string | нет | Legacy-настройка, сохраняется для совместимости |
| `admin:media:max_upload_mb` | string | нет | Действующий предел загрузки не выше потолка установки; включается в бэкап |
| `admin:storage:overview:v2` | JSON | 30 с | Агрегированная статистика БД/вложений/аватаров/ФС; не бэкапируется |
| `login:attempts:ip:{ip}`, `login:attempts:account:{digest}`, `login:attempts:pair:{ip}:{digest}` | string | 60 секунд | Атомарные счётчики входа; digest имени |
| `register:attempts:{ip}`, `ws:ticket-requests:{user_id}` | string | 60 секунд | Лимиты регистрации/WS-тикетов |
| `media:upload-attempts:{user_id}`, `emoji:upload-attempts:{user_id}`, `search:attempts:{user_id}` | string | 60 секунд | Лимиты ресурсов на пользователя |

Redis не является источником истины для истории и личных резервных кодов. Обычный перезапуск с сохранённым томом не обязательно теряет ключи; при очистке данных:

- все пользователи должны войти заново (маркеры refresh потеряны);
- presence и offline-inbox сбрасываются;
- групповые позиции прочтения возвращаются к нижней границе `start`;
- настройки медиа возвращаются к значениям из `config.py`, теряются статусы профилей и временные коды восстановления;
- личные резервные коды PostgreSQL сохраняются, но их погашение требует работающего Redis (лимиты и отзыв сеансов).

## 4. Миграции

Цепочка Alembic линейная, текущая head — `48_rich_message_content`.

| Ревизия | Что делает | Примечание |
|---|---|---|
| `01_media_files` | Создаёт `media_files` | Историческая стартовая точка |
| `02_reactions_and_replies` | Реакции и ответы в старой схеме | |
| `03_group_media_reactions` | Групповые медиа и реакции | |
| `04_message_read_at` | Прочтение сообщений | |
| `05_unique_constraints` | Уникальные ограничения контактов и участников | |
| `06_indexes` | Индексы сообщений | |
| `07_add_chat_models` | `custom_emojis`, `chats`, `chat_members`, `chat_messages` | |
| `08_drop_old_tables` | Удаляет `messages`, `groups`, `group_*` | `downgrade()` пустой — откат невозможен |
| `09_fix_media_files_fk` | Перенацеливает FK `media_files` на `chat_messages` | |
| `10_increase_emoji_column` | Увеличивает колонку emoji | |
| `11_drop_nonce_tag` | Удаляет `nonce`/`tag` из `chat_messages` | Старые pre-GCM записи; удаление колонок необратимо |
| `12_add_avatars` | `user_avatars`, `chat_avatars` | |
| `13_delivery` | `message_delivery` | |
| `14_read_positions` | `chat_members.last_read_message_id` | |
| `15_media_access_indexes` | Индексы путей медиа/аватаров и `chat_messages.media_id` | Без изменения содержимого |
| `16_channels` | Каталог каналов и владельцы | Старые группы не меняются |
| `17_message_threads` | Якоря и `thread_root_id` | История сохранена |
| `18_message_mentions` | Упоминания участников | Без открытого индекса текста |
| `19_emoji_ownership` | Nullable `uploader_id` у стикеров | Старые стикеры admin-only для удаления |
| `20_direct_visibility` | `chat_members.hidden` | Все существующие диалоги видимы; история и членство без изменений |
| `21_user_blocks` | Личная таблица блокировок | Backfill старых блокировок, без создания контактов |
| `22_chat_archive` | Архив групп и каналов | По умолчанию активны; downgrade запрещён при наличии архивов |
| `23_chat_favorites` | Личное избранное на уровне членства | По умолчанию выключено; downgrade запрещён при наличии избранных |
| `24_manual_unread` | Личная отметка непрочитанного | UUID поколения отметки, отдельно от read position; downgrade защищён |
| `25_thread_follows` | Персональная подписка на тред | FK на anchor и членство, сохранение истории и приватности |
| `26_thread_reads` | Независимая позиция чтения треда | Существующие подписки сохраняются, старые ответы считаются прочитанными |
| `27_last_seen` | Фактическая активность и видимость времени | Старые данные не выдаются за присутствие, видимость по умолчанию включена |
| `28_saved_messages` | Личные закладки сообщений | Уникальность пары пользователь/сообщение, FK на членство и сообщение, каскад удаления |
| `29_pinned_messages` | Общие закреплённые сообщения | Каскад чата/сообщения, автор закрепления nullable, не более 50 на чат |
| `30_notification_preferences` | Синхронизация личных уведомлений | Nullable: настройка ещё не импортирована; downgrade запрещён при наличии выбора |
| `31_invite_management` | Управление приглашениями | Nullable legacy даты, конечный срок новых кодов и отзыв; downgrade защищён |
| `32_account_activation` | Обратимое отключение аккаунтов | NOT NULL `is_active`, timestamp, запрет downgrade при отключённых |
| `33_server_roles` | Дополнительные серверные администраторы | NOT NULL `is_admin` default false, только активные, downgrade защищён |
| `34_bot_tokens` | Машинные аккаунты и ключи | NOT NULL `is_bot` default false, не admin; `bot_tokens`, SHA-256, scopes, срок, отзыв, downgrade запрещён при наличии ботов |
| `35_incoming_webhooks` | Одноканальные входящие вебхуки | FK (chat_id, bot_id) на членство ON DELETE CASCADE, хэш, срок действия и отзыв |
| `36_outgoing_webhooks` | Подписанные исходящие события | Конфигурация на членство, шифрованный ключ подписи, ID-only outbox и ограниченные попытки |
| `37_recovery_notices` | Приватные уведомления восстановления | Время последней выдачи и успешного сброса пароля; downgrade запрещён при наличии отметок |
| `38_personal_recovery` | Личные резервные коды | Таблица SHA-256 дайджестов, FK владельца CASCADE, составной PK и срок; downgrade защищён при наличии кодов |
| `39_media_blobs` | Физическая дедупликация | Nullable blob_id, исходные пути сохранены; downgrade запрещён при наличии blob |
| `40_temporary_dnd` | Временное Не беспокоить | Nullable UTC-срок, downgrade защищает активные периоды |
| `41_scheduled_dnd` | Ежедневные тихие часы | Три nullable поля, CHECK all-or-none, downgrade защищает настроенные расписания |
| `42_group_mentions` | Снимки массовых упоминаний | Nullable тип, приватные получатели по членству, downgrade защищает историю |
| `43_admin_audit` | Неизменяемый журнал администрирования | Типизированные записи; downgrade запрещён, если журнал непустой |
| `44_video_posters` | Обложки видео | Один ограниченный JPEG на blob, downgrade непустых данных запрещён |
| `45_totp_login_core` | TOTP core | private user_totp, backup digests, login tickets; auth_epoch; два физических auth-поля переименованы, downgrade guard |
| `46_totp_management` | TOTP management | pending proof и private audit, downgrade guard |
| `47_factor_session_epoch` | Durable factor epoch | подписанный epoch сессии и точная связь recovery proof с родительским ticket |
| `48_rich_message_content` | Additive rich-v1 | format/projection + canonical encrypted doc, CHECK/trigger/partial index; legacy bytes untouched, downgrade запрещён |

### Чистая установка

`python -m app.scripts.bootstrap_db`:

1. Проверяет, что `CRYPTO_KEY` — 64 hex-символа.
2. Если БД пустая, создаёт таблицы по актуальным моделям и ставит stamp `48_rich_message_content` в одной транзакции.
3. Если БД непустая:
   - при предыдущей ревизии требуется штатный `alembic upgrade head`, а не bootstrap;
   - при неизвестной ревизии или отсутствии ожидаемых таблиц прекращает работу.
4. Создаёт администратора `ADMIN_USERNAME`, если пользователей нет. Пароль берётся из `ADMIN_PASSWORD` или запрашивается интерактивно.

### Существующая база

- Существующую схему обновляйте по цепочке через `python -m alembic upgrade head`; не пропускайте миграции и не меняйте stamp вручную.
- Для production — согласованный бэкап и миграции из проверенного нового образа при остановленном старом API, см. [DEPLOYMENT.md](DEPLOYMENT.md).
- `alembic/env.py` загружает `.env` через python-dotenv и берёт `DATABASE_URL` из окружения.

### Правила изменения схемы

- Новые изменения — только новой миграцией; уже применённые файлы не редактировать.
- Автогенерацию проверять вручную: `alembic revision --autogenerate -m "..."`.
- Миграции и откат проверять на копии production-БД.
- Не переписывать историческую цепочку: она рассчитана на уже существовавшие таблицы.

## 5. Жизненный цикл данных

| Событие | Последствия |
|---|---|
| Регистрация | `users` + пометка инвайта |
| Добавление контакта | Две строки `contacts` со статусом `accepted` |
| Блокировка | Вставка/удаление своей записи `user_blocks`; сохраняется совместимость со старой отметкой блокировки |
| Отправка сообщения | `chat_messages` + `message_delivery` + обновление непрочитанного |
| Редактирование | Новый `content_encrypted` (rich: также `rich_content_encrypted`), новая версия доставки |
| Удаление сообщения | `is_deleted=true`, версия доставки обновляется; вложение без живых ссылок удаляется после commit |
| Реакция | Вставка/удаление `chat_message_reactions`, новая версия |
| Прочтение | `chat_members.last_read_message_id` |
| Удаление чата | CASCADE сообщений и членов; файлы удаляются после commit |
| Удаление аккаунта | CASCADE сообщений, реакций, контактов, членства, инвайтов; файлы удаляются после commit |
| Очистка медиа | Удаление записей media_files и файлов по общему TTL (включая старые живые вложения) и заброшенных загрузок |
| Личное восстановление (0.9.48) | Погашение одного кода меняет пароль, удаляет всю пачку и отзывает все сеансы |
| Смена пароля, роли, активности | Временные коды инвалидируются, личные коды удаляются с 0.9.48 |
| Восстановление новой копии | Старые сессии Redis не восстанавливаются, машинные ключи отзываются, исходящая очередь отменяется; личные коды удаляются с 0.9.48 |

Отдельной политики хранения сообщений в БД нет. Квота проверяется при загрузке вложений.

### Треды (миграция 17)

- `message_threads(root_id PK, chat_id FK CASCADE)` — стабильный ID корня и чат; уникальная пара `(chat_id, root_id)`.
- `chat_messages.thread_root_id` nullable; составной FK `(chat_id, thread_root_id)` на тред запрещает связь между разными чатами. Индекс `(chat_id, thread_root_id, id)` обеспечивает выборку ленты и ответов.
- Удаление исходного сообщения/акаунта не удаляет якорь и чужие ответы. Удаление чата каскадно удаляет его треды. Существующие сообщения после миграции имеют `NULL` и не переписываются.

### Подписки и коллекции

- `thread_follows`: составной PK (user_id, root_id), chat_id, following, last_read_reply_id (позиция не FK). FK на стабильный тред и текущую пару членства, CASCADE.
- `saved_messages`: id PK, user_id, chat_id, message_id FK CASCADE, saved_at; UNIQUE(user_id,message_id), FK(chat_id,user_id) на членство CASCADE. Личные закладки; ACL исходного сообщения повторно проверяется при выдаче.
- `pinned_messages`: id PK, chat_id и message_id FK CASCADE, pinned_by_id FK SET NULL, pinned_at; UNIQUE(message_id). Не более 50 закреплений на чат (ограничение сервиса).

### Упоминания (миграция 18)

`message_mentions(message_id, user_id, username)` — составной PK, FK на сообщение и пользователя CASCADE, индекс `(user_id,message_id)`. Идентификатор устойчив к переименованию. Тексты по-прежнему зашифрованы, отдельного plaintext-индекса нет. Каталог проверяет текущее членство в чате.

### Боты и API-токены

`users.is_bot` отделяет машинные аккаунты; они не имеют человеческих сессий или административных ролей. `bot_tokens`: FK bot_id с CASCADE, name, уникальный SHA-256 token_hash (не исходный ключ), короткий prefix, маска scope 1–7, created_at, expires_at, revoked_at. Выдача/отзыв сериализуются блокировкой строки бота; деактивация отзывает ключи атомарно.

### Входящие вебхуки

`incoming_webhooks` связывает ключ с одной парой (chat_id, bot_id) через FK на уникальное членство. При исключении бота или удалении группы запись каскадно удаляется; деактивация отзывает ключи атомарно. Уникальный SHA-256 token_hash, частичный prefix, даты создания/истечения/отзыва. При переданном event_id для идемпотентной доставки из ID вебхука и event_id вычисляется UUID, используется существующий реестр доставки сообщений. Начиная с 0.9.47 event_id опционален: без него client_id отсутствует, каждый успешный запрос создаёт новое сообщение.

### Исходящие вебхуки

`outgoing_webhooks`: фиксированное членство (FK CASCADE), URL, trigger, шифрованный AES-GCM ключ подписи, срок/отзыв, последняя диагностика и dropped_count. `outgoing_deliveries`: FK webhook/message с CASCADE, уникальная пара, created_at/next_attempt_at, attempts 0–3, state pending/sending/delivered/failed/cancelled. Никаких копий текста или ответов получателя. В одной транзакции с новым сообщением создаются записи matching; воркер claim FOR UPDATE SKIP LOCKED с lease, повторно проверяет ACL и состояние, терминальные записи хранятся 7 дней.

Массовое упоминание хранит тип (channel/here) в chat_messages и приватный снимок group_mention_recipients (message_id, member_id). Каскадное удаление членства убирает групповое упоминание; аудитория не передаётся клиенту.

### Обложки видео

`video_posters` (миграция 44) — один JPEG BYTEA размером 1..65536 байт на `media_blobs.id`, FK ON DELETE CASCADE. Учет в глобальной физической и персональной квотах; восстановление включает строку в дампе PostgreSQL. Доступ только через логический ACL оригинального видео, не по blob ID. Downgrade непустой таблицы запрещён.
