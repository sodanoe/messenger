# WebSocket: события сервера → веб-клиент (P2-09)

Контракт сервера на `f792aef`. P2-09 добавляет обработку уже существующего `contacts_online` на клиенте без изменения формата событий.

## Соединение и доставка

`frontend/src/hooks/useWebSocket.js` запрашивает одноразовый билет через `POST /auth/ws/ticket`, затем открывает `/ws?ticket=…` относительно базы API. Билет живёт 30 с; `app/routers/ws.py` забирает его через GETDEL, при отсутствии записи вызывает `close(1008)` до принятия соединения (см. также `app/routers/auth.py`, `app/services/token_service.py`). Клиент каждые 20 с отправляет текст `ping`. Для `app/ws/session.py` любой `websocket.receive` — heartbeat, отдельного JSON-ответа нет. Таймаут ожидания 35 с, TTL присутствия 30 с, пересмотр контактов каждые 10 heartbeat.

Для изменений чата и сообщений сервисы вызывают `app/ws/notifier.py` после commit. Указанные ниже адресаты — цели рассылки, не подтверждение получения. `app/ws/pubsub.py` кладёт JSON в Redis inbox пользователя, обновляет TTL ключа до 300 с и публикует сигнал. При сигнале или подключении воркер с локальным соединением извлекает записи через LPOP до отправки. `app/ws/manager.py` ставит их в очереди локальных сокетов пользователя (лимит 100 на сокет; при переполнении соединение исключается). `contacts_online` идёт прямо в менеджер, минуя inbox.

Нет прикладного ACK, общей нумерации событий или гарантии доставки на все устройства. Повторное подключение в хуке само по себе не сверяет историю. Источник истины — PostgreSQL, не очередь. В `new_message` есть открытый текст; серверное шифрование хранения не означает E2EE или защиты содержимого Redis.

## Матрица событий

Один `send_json` — объект с полем `type` (строка из первого столбца). Остальные поля верхнего уровня перечислены отдельно. ID — целые числа, `?` означает допустимый `null`, не отсутствие ключа. Пути сервисов относительно `app/services/`; для присутствия источник — `WsSession` в `app/ws/session.py`. Диспетчер — `useWebSocket.js` → `frontend/src/utils/wsMessageEvents.js` и `frontend/src/store/useAppStore.js`.

| `type` | Поля кроме `type` | Источник и адресаты | Реакция клиента | Тест (начало имени) |
|---|---|---|---|---|
| `new_message` | `id`, `chat_id`, `sender_id`, `sender_username` (строка?), `content` (строка), `created_at` (ISO-строка), `media_url` (строка?), `reply_to` (объект?) | `message_service.py:send_message` → участники direct/group кроме отправителя | Чужое сообщение в открытом чате добавляет по ID без дубля, иначе ставит unread и вызывает уведомление. Обновляет превью и время, сортирует чаты. | `new_message: direct`, `new_message: group` |
| `message_edited` | `message_id` | `message_service.py:edit_message` → все участники | Нет ни текста, ни `chat_id`. В открытом чате ждёт строку с этим ID, запрашивает историю с cursor = ID + 1 и меняет только текст. При замене строки поздней историей возможен повторный запрос. Ошибка GET может оставить старый текст; превью не обновляется. | `message_edited` |
| `message_deleted` | `chat_id`, `message_id` | `message_service.py` после `soft_delete` → все участники | Удаляет из загруженных сообщений по ID без проверки `chat_id`. | `message_deleted` |
| `reaction_update` | `chat_id`, `message_id`, `reactions` (массив) | `reaction_service.py` при добавлении/снятии → все участники | Заменяет весь массив по ID сообщения без проверки `chat_id`, включая очистку через `[]`. | `reaction_update` |
| `group_member_added` | `chat_id`, `chat_name` (строка?) | `member_service.py` → добавленный пользователь | Показывает уведомление и заменяет список чатов по успешному `GET /chats/`; ошибку запроса игнорирует. | `group_member_added` |
| `member_removed` | `chat_id`, `chat_name` (строка?) | `member_service.py:remove_member` → исключённый либо вышедший пользователь | Показывает уведомление, убирает чат из списка, очищает текущий чат и сообщения только при совпадении ID. | `member_removed` |
| `chat_deleted` | `chat_id` | `chat_service.py:delete_chat` → участники до удаления direct/group | Убирает чат, закрывает при совпадении ID; уведомление только для известной группы. | `chat_deleted` |
| `user_online` | `user_id` | `connect` → accepted-контакты; `_refresh_contacts` → вновь добавленные | Ставит `is_online=true` в `chats` по `other_user_id`. | `user_online / user_offline` |
| `user_offline` | `user_id` | `cleanup` последнего локального соединения → сохранённые контакты; `_refresh_contacts` → выбывшие | Ставит `is_online=false` по тому же ключу. | `user_online / user_offline` |
| `contacts_online` | `user_ids` (непустой массив ID) | `_send_online_contacts` при подключении → локальные сокеты самого пользователя; перечислены accepted-контакты с активным ключом присутствия | В загруженных `chats` ставит `is_online=true` только для direct с перечисленными `other_user_id`. Группы и статусы остальных не меняет. | `contacts_online: mark`, `contacts_online: ignore` |

`reply_to`, если не null: `id`, `sender_id`, `content` (превью), `media_url` (строка?). В отличие от истории, `_build_reply_payload` не добавляет имя автора. Элемент `reactions`: `emoji`, `user_id` и необязательный `custom_emoji_url` при найденном пользовательском эмодзи. `new_group_message`, `group_message_deleted`, `group_reaction_update` — совместимость на стороне клиента, не отдельные эмиттеры текущего сервера.

## Воспроизведение

Из корня: `env -i PATH="$PATH" node --test frontend/tests/P2_09.websocket.test.mjs frontend/tests/v5_P1_02.test.mjs`.

Тесты подают синтетический JSON в зарегистрированный `onmessage` и проверяют действия настоящего store. В Node VM подменены импорты окружения, React, Zustand, сокет, API, хранилище браузера и уведомления. Проверяется клиентская реакция, не работа Redis, маршрутов, браузера или гарантия доставки. Дополнительные сценарии закрытого чата и гонок истории — `frontend/tests/v5_P1_01.test.mjs` и `frontend/tests/v5_P1_02.test.mjs`.

Для `contacts_online` проверены несколько собеседников, сохранение остальных статусов, группы, повторы ID, неизвестный ID и последующий `user_offline`. Пустой массив и значения вместо массива игнорируются; из элементов учитываются только безопасные целые числа JS без преобразования строк. Клиент не хранит снимок для будущих чатов: если кадр пришёл до загрузки списка или список позднее заменён HTTP-ответом, статус из кадра не гарантирован.
