# React 19.3: проверка переходов локальной панели (Vikunja №49)

[English](https://github.com/sodanoe/messenger/blob/master/docs/en/STACK_VIEWTRANSITION_1.1.md) ([локально](en/STACK_VIEWTRANSITION_1.1.md)) · **Русский**

**27.12.2026 · Messenger 1.1.0, исходный commit `d1f3a775e1861fbb052336a196392d8ef66e71f9`. Решение: не внедрять ViewTransition.** Измерено на отдельной локальной сборке с синтетическими аккаунтами/чатами и disposable PostgreSQL/Redis на loopback-портах. Рабочий checkout, API, БД, сервер и состояние доставки не менялись. Код эксперимента не входит в продукт.

## Что сравнивали

В рамках [исследования стека](STACK_RESEARCH_1.0.md) проверили стабильный экспорт `ViewTransition` и `startTransition` в закреплённом React/ReactDOM 19.3.1. Правая панель контакта уже использует CSS enter-анимацию (200 ms desktop, 220 ms mobile) и содержит приватный профиль/галерею; снимать её как browser snapshot не стали.

Для малорискового прототипа выбрали **публичный экран «О приложении»** (версия, лицензии, история релизов):

- Off — прежнее непосредственное переключение локального `screen`, без анимации.
- CSS — такое же непосредственное переключение, с декоративным enter fade/slide 120 ms на публичном содержимом.
- VT — React `startTransition` только для обычных действий открыть/вернуться из About; `ViewTransition default="none"` с enter/exit 120 ms. Именованный snapshot — только публичный wrapper. В эксперименте документ root исключён CSS `view-transition-name: none !important`; глобальный Zustand, история, composer, ACL, сессии, unread и chat navigation не переводились в transition. Escape, внешняя смена чата/отзыв сеанса остаются обычными срочными действиями. Reduced-motion или отсутствие API/поддержки классов — прямое переключение.

Первичные источники: [React 19.3](https://react.dev/blog/2026/09/09/react-19-3), [ViewTransition](https://react.dev/reference/react/ViewTransition), [startTransition](https://react.dev/reference/react/startTransition). React использует browser View Transition API, обнаруживает enter/exit и может ждать capture, fonts/images и завершения предыдущих анимаций. Ручной `document.startViewTransition` в реализации не вызывали; в отдельном проверочном браузерном прогоне только наблюдали вызовы React.

## Измерения

Chrome 159 headless, desktop 1280×800 и mobile viewport 390×844; одна локальная production Vite-сборка, без конкурирующего тяжёлого QA. Каждый режим/viewport: один cold open/close, три warm-up и **30 измеренных warm open/close** после завершения предыдущей анимации. Инициация — реальный обработчик DOM click в браузере (программный click без межпроцессных задержек драйвера). Readiness — время от click до появления корректного видимого DOM панели по MutationObserver; дополнительно время до двух requestAnimationFrame после commit как приближение визуальной готовности, а не аппаратно измеренный first paint или INP. Порог для p95: ухудшение не более 10% и не более 16 ms. Все времена в ms.

| Viewport | Режим | Open DOM p50/p95 | Close DOM p50/p95 | Open 2-rAF p95 | Close 2-rAF p95 |
|---|---|---:|---:|---:|---:|
| Desktop | Off | 3.50 / 4.20 | 2.85 / 3.30 | 18.30 | 18.30 |
| Desktop | CSS | 3.50 / 4.30 | 2.75 / 3.30 | 18.40 | 34.80 |
| Desktop | VT | 22.95 / 23.70 | 23.35 / 23.90 | 51.70 | 52.50 |
| Mobile | Off | 3.40 / 4.20 | 2.90 / 3.30 | 18.20 | 18.30 |
| Mobile | CSS | 3.50 / 4.00 | 2.70 / 3.30 | 18.40 | 34.80 |
| Mobile | VT | 22.50 / 23.20 | 23.15 / 23.80 | 51.60 | 51.60 |

VT действительно активировался в 30/30 измеренных open и close на обоих viewport. Относительно Off p95 commit ухудшился на **+19.5/+20.6 ms desktop и +19.0/+20.5 ms mobile** (оба порога нарушены). CSS entry не дал сопоставимого ухудшения commit. Разброс двух rAF зависит от фазы кадров/таймера, поэтому не интерпретируем эту метрику как точное визуальное время. Длинных задач >50 ms не наблюдали ни в одном из шести замеров. Cold About с lazy chunk был порядка 291–332 ms от click до корректного DOM (по одному измерению, без статистического вывода). Все шесть серий сохранили исходный Markdown-черновик и прежнюю unread state.

## Безопасность и взаимодействия

Отдельный прогон Chromium desktop/mobile и WebKit iPhone 13 emulation, с test-only наблюдением browser API:

- До/после snapshot update вычисленный root name оставался `none`; именован был только публичный wrapper About. `::view-transition-old(root)` имел `animation-name: none`; внутренние zero-duration root-group операции React не являются доказательством захвата приватного DOM. Это браузерная проверка данной реализации, а не формальная гарантия защиты снимков произвольного компонента.
- Обычный Back с клавиатуры прошёл. В тесте быстрого Escape → A→B→C не появлялся устаревший экран; черновик A сохранился. После click нативный фокус в трёх режимах переходил в BODY (прежнее поведение; VT его не улучшил); явная клавиатурная фокусировка Back/профиля работала.
- Срочный Escape при реально активной анимации удалял DOM панели за 1.6 ms desktop, 1.6 ms mobile Chromium, 3.0 ms WebKit iPhone, **но browser ViewTransition всё ещё был активен при удалении DOM**. Это недостаточная гарантия мгновенного визуального закрытия. При logout login DOM появлялся примерно за 41.7 ms, private DOM отсутствовал, однако публичный ViewTransition всё ещё был активен. При удалённом revoke login DOM появился примерно за 1351.7 ms: private DOM отсутствовал, transition уже завершился. Отозванная сессия доставлена после 120 ms анимации; нельзя считать это доказательством отмены snapshot непосредственно в момент revoke.
- Reduced-motion и искусственно отключённый browser API — **0 вызовов ViewTransition**, прямой переход и срочный close без активной анимации. Эти ограничения обязательны для любого будущего эксперимента.
- Axe 4.14.1: одинаковый существующий finding `label-content-name-mismatch` (serious) в Off/CSS/VT Chromium desktop и mobile, также Off/VT WebKit iPhone. Повтор с точным target подтвердил button `._subHeader_1pv1c_297` (исходный `styles.subHeader` в `ProfilePanel.jsx`), видимый текст **«О ПРИЛОЖЕНИИ»**, aria-label **«Назад к профилю»**. Это дефект baseline, не новая проблема VT. Отдельно исправить accessible name, чтобы он включал видимый текст, с RU/EN и axe. Данный эксперимент product code не меняет.

Первый запуск остановился на ожидаемом начальном in-flight unread read acknowledgement, после ожидания стабильного read state весь benchmark завершился. Отдельный повтор безопасности/axe использовал только reset fixture username login counters на собственном non-default loopback Redis после ожидаемого 429 при создании множества synthetic browser profiles; production rate limits не ослаблялись. Все disposable контейнеры удалены. Реальные Android/iOS, живой production network, INP пользователя и захват произвольных приватных панелей не проверялись.

## Вывод

Сохранить текущие прямые локальные переключения и существующую CSS-анимацию там, где она уже есть. VT добавил около 20 ms p95 к readiness и не улучшил focus; кроме того, активная snapshot-анимация переживала срочное DOM-закрытие/выход. Польза более плавного декоративного exit не оправдывает эти издержки и добавленную сложность безопасности. **Не включать эксперимент, не захватывать приватные панели, не добавлять глобальные view-transition правила.** Вернуться к React VT только при конкретном неудовлетворительном UX-сценарии, который нельзя решить небольшим CSS/обычным локальным state, с новым измерением и доказанным прерыванием snapshot. Отдельно рассмотрим описанное существующее a11y-замечание и уважение reduced-motion в старых CSS-анимациях.
