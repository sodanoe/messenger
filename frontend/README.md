# messenger-frontend

React-клиент мессенджера. Общается с FastAPI по HTTP и WebSocket, работает в том же origin, что и API (или через Vite-прокси в разработке).

## Стек

- React 19 + Vite 8
- Zustand 5 — состояние
- CSS Modules — стили и темы
- emoji-mart — emoji-пикер
- react-syntax-highlighter — подсветка кода
- react-hot-toast — уведомления
- PWA: `public/manifest.json`, `public/sw.js`

## Требования

- Node.js 26 LTS (22.18+ / 24 поддерживаются совместимыми зависимостями; основной QA на 26)
- npm
- Работающий backend на `http://127.0.0.1:8000` (или другой `VITE_PROXY_TARGET`)

## Разработка

```bash
cd frontend
npm ci --legacy-peer-deps
npm run dev -- --host 127.0.0.1
```

Vite проксирует `/api/v1` (HTTP и WebSocket), а также старые пути для совместимости на `http://127.0.0.1:8000`. Другой адрес:

```bash
VITE_PROXY_TARGET=http://127.0.0.1:8001 npm run dev
```

`VITE_API_URL` при локальной разработке оставьте пустым: клиент использует `window.location.origin` и добавляет `/api/v1`. Значение с уже указанным `/api/v1` поддерживается без двойного префикса.

## Сборка

```bash
npm run lint
npm run build
```

Результат — `dist/`. Для production скопируйте содержимое в каталог Nginx и настройте `try_files $uri $uri/ /index.html`. Если frontend и API на одном origin, `VITE_API_URL` можно не задавать.

### Версия сборки

На экране входа и в профиле отображается commit запущенного JavaScript. В production статический `/version.json` содержит тот же SHA (не путать с версией API). Для Docker передайте SHA чистого checkout:

```bash
# Из корня репозитория
docker build --build-arg VITE_BUILD_SHA="$(git rev-parse --short=12 HEAD)" -t messenger-frontend frontend
```

При сборке непосредственно в Git Vite определит SHA сам (`-dirty` означает локальные изменения); без Git и аргумента версия будет `unknown`. Сравните отображаемый SHA с `git rev-parse --short=12 HEAD` на сервере. `/version.json` рекомендуется отдавать без кеширования. В собранном приложении проверка выполняется каждые 45 секунд на видимой вкладке, при фокусе и восстановлении сети; при отличии версии или известного SHA внизу чатов появляется кнопка обновления. Переход на URL с уникальным query-параметром получает свежий HTML и хешированные assets без очистки авторизации. Перезагрузка только вручную, с предупреждением о несохранённых черновиках.

### История выпусков

Меню аватара → «О приложении» показывает версию текущей сборки и пять последних выпусков; предыдущие можно раскрыть. Источник один: корневой `CHANGELOG.md`. После обновления журнала и `frontend/src/release.json` выполните **из корня репозитория**:

```bash
python3 frontend/scripts/sync_changelog.py
python3 frontend/scripts/sync_changelog.py --check
python3 -m unittest frontend.scripts.check_sync_changelog
```

Коммитьте также сгенерированный `frontend/src/changelog.generated.json`. Vite проверяет номер релиза и SHA исходного журнала, если журнал доступен. Docker-контекст frontend содержит готовый JSON, поэтому не требует Python, Git или второй копии Markdown. Текст истории ведётся на русском; интерфейс поддерживает оба языка.

## Переменные

| Переменная | Назначение |
|---|---|
| `VITE_API_URL` | Origin сервера API (или URL, заканчивающийся на `/api/v1`); пусто — текущий origin |
| `VITE_BUILD_SHA` | SHA checkout, передаваемый при Docker-сборке; не секрет |
| `VITE_PROXY_TARGET` | Куда Vite проксирует API в разработке (по умолчанию `http://127.0.0.1:8000`) |

## Структура

```text
src/
├── App.jsx
├── pages/          # LoginPage, ChatPage
├── components/     # ChatWindow, Sidebar, RightPanel
├── services/       # API-клиент и методы
├── realtime/       # transport, events, sync
├── store/          # Zustand-срезы
├── hooks/          # WebSocket, медиа, уведомления
├── utils/          # разметка сообщений
└── i18n.js         # русский/английский
```

## Особенности

- Приватные изображения загружаются через `api()` с Bearer и Blob URL; токен не попадает в URL. Галерея загружает только видимые и соседние изображения, файлы скачиваются по нажатию.
- Access-токен хранится в `localStorage` (`msng_token`), refresh — в HttpOnly cookie.
- История виртуализирована; realtime-клиент восстанавливает пропущенные события через `/changes`, обновления тредов привязаны к корню.
- Sidebar отвечает за навигацию; SearchPanel за поиск, ProfilePanel за профиль и настройки. `services/messages.js` общий для всех типов чатов, `services/customEmojis.js` дедуплицирует запросы списка стикеров.
- Сервис-воркер обрабатывает клики по уведомлениям, но не кэширует приложение офлайн.

### Оформление

Рабочая лента — единственный интерфейс с 0.9.16. Старое предпочтение classic/workspace удалено без влияния на цветовую тему. Аватары участников получаются одним запросом на открытую группу; кеш измерений учитывает границы серий сообщений одного автора.

В рабочем стиле последовательные сообщения одного автора объединяются визуально; новый автор, дата или пауза более пяти минут начинает новую серию. У всех сообщений остаётся собственное время.
