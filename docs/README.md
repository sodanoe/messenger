# Документация messenger / Documentation

Документы описывают текущий код. При изменении архитектуры, контрактов или деплоя обновляйте соответствующий документ вместе с кодом. Для двуязычных пар проверяйте обе версии; релизы — в [CHANGELOG](../CHANGELOG.md).

## Начало работы / Start here

| Русский | English | Когда читать / Purpose |
|---|---|---|
| [Быстрый старт](GETTING_STARTED.md) | [Getting started](en/GETTING_STARTED.md) | Установка / Installation |
| [Руководство пользователя](USER_GUIDE.md) | [User guide](en/USER_GUIDE.md) | Повседневная работа / Daily workflows |
| [Разработка](DEVELOPMENT.md) | [Development](en/DEVELOPMENT.md) | Локальное окружение и миграции / Local environment and migrations |
| [Архитектура](ARCHITECTURE.md) | [Architecture](en/ARCHITECTURE.md) | Компоненты и потоки данных / Components and data flow |
| [API](API.md) | [API](en/API.md) | HTTP, WebSocket, ошибки / HTTP, WebSocket, errors |
| [Модель данных](DATA_MODEL.md) | [Data model](en/DATA_MODEL.md) | PostgreSQL, Redis, миграции / PostgreSQL, Redis, migrations |
| [Развёртывание](DEPLOYMENT.md) | [Deployment](en/DEPLOYMENT.md) | Compose, HTTPS, обновления, бэкапы / Compose, HTTPS, upgrades, backups |
| [Эксплуатация](OPERATIONS.md) | [Operations](en/OPERATIONS.md) | Диагностика, восстановление / Diagnostics and recovery |
| [Безопасность](SECURITY.md) | [Security](en/SECURITY.md) | Аутентификация, ACL, шифрование, ограничения / Auth, ACL, encryption, limitations |
| [Контракт TOTP](TOTP_BACKEND.md) | [TOTP contract](en/TOTP_BACKEND.md) | MFA, восстановление и эксплуатация / MFA, recovery and operations |
| [Тестирование](TESTING.md) | [Testing](en/TESTING.md) | Изолированный QA, CI и browser / Disposable QA, CI and browser |
| [PostgreSQL](POSTGRES_DIAGNOSTICS.md) | [PostgreSQL](en/POSTGRES_DIAGNOSTICS.md) | Измерения и безопасная диагностика / Measurements and safe diagnostics |
| [Realtime](REALTIME_RECOVERY.md) | [Realtime](en/REALTIME_RECOVERY.md) | Восстановление после Redis/WS сбоев / Redis/WS fault recovery |
| [Roadmap](ROADMAP.md) | [Roadmap](en/ROADMAP.md) | Будущие задачи, без обещания сроков / Future work, no schedule commitment |

[DECISIONS.md](DECISIONS.md) — ADR (Russian; recent decisions include English summaries).

## Исторические исследования / Historical evidence

Эти материалы сохраняют результаты конкретных выпусков и экспериментов, а не текущую конфигурацию или гарантию производительности. These are point-in-time records, not current configuration or SLA.

- [AUDIT 0.9](AUDIT_0.9.md), [AUDIT 1.0](AUDIT_1.0.md) — исторические проверки / Historical reviews (RU).
- [Stack research RU](STACK_RESEARCH_1.0.md) · [EN](en/STACK_RESEARCH_1.0.md) — исследование PostgreSQL, Redis, React / Stack research.
- [React ViewTransition RU](STACK_VIEWTRANSITION_1.1.md) · [EN](en/STACK_VIEWTRANSITION_1.1.md) — измеренный отказ от внедрения / Measured decision not to adopt.

## Как обновлять / Maintenance

- Изменили маршрут, событие или схему — обновите API и DATA_MODEL. / Route, event or schema changes: API and DATA_MODEL.
- Изменили поток, компонент или решение — ARCHITECTURE и DECISIONS. / Flow, component or decision changes: ARCHITECTURE and DECISIONS.
- Изменили деплой, восстановление, безопасность или QA — DEPLOYMENT, OPERATIONS, SECURITY или TESTING. / Deployment, recovery, security or QA changes: update the relevant document.
- Не публикуйте секреты, личные данные, бэкапы или частные operational scripts; используйте плейсхолдеры. / No secrets, personal data, backups or private operational scripts; use placeholders.
- Проверьте обе версии и ссылки: `python3 docs/check_translations.py --refresh`, затем `python3 docs/check_translations.py`. / Review both language versions and links before refreshing fingerprints.

[README (EN)](../README.md) · [README (RU)](../README.ru.md) · [OpenAPI application](../app/main.py) (runtime `/docs`).
