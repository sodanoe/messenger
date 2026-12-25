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

- Node.js 22.12+ или 24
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

## Переменные

| Переменная | Назначение |
|---|---|
| `VITE_API_URL` | Origin сервера API (или URL, заканчивающийся на `/api/v1`); пусто — текущий origin |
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

- Приватные медиа загружаются через `api()` с Bearer и `Blob`, а не через `<img src>`: токен не попадает в URL.
- Access-токен хранится в `localStorage` (`msng_token`), refresh — в HttpOnly cookie.
- История виртуализирована; realtime-клиент восстанавливает пропущенные события через `/changes`.
- Сервис-воркер обрабатывает клики по уведомлениям, но не кэширует приложение офлайн.
