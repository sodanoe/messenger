# Деплой и обслуживание

Для обычной установки используйте **`bash install.sh`** из корня проекта.

| Где | Назначение |
|---|---|
| `selfhost/compose.yml` | Целый самостоятельный стек: API, SPA/Nginx, PostgreSQL, Redis |
| `selfhost/{install,backup,restore,update}.sh` | Реализации подкоманд; запускайте через корневой `install.sh` |
| `selfhost/common.sh` | Общие проверки и Compose-команды, без дублирования |
| `check-ready.sh` | Общая проверка готовности, в том числе для внешнего VPS webhook |
| `nginx_vps.conf` | Шаблон внешнего Nginx (HTTPS, SPA и прокси API/WS/медиа) |

`docker-compose.yml` (локальная разработка), `docker-compose.prod.yml` (существующий VPS) и `Dockerfile` остаются в корне для совместимости с текущей инфраструктурой. `frontend/Dockerfile` остаётся сборщиком SPA для VPS, `frontend/Dockerfile.web` — полноценным web-контейнером для standalone.

Частный `server_deploy.sh`, `webhook.py`, ключи и секреты живут только на сервере. Репозиторий не содержит персональную конфигурацию VPS или webhook. См. [подробные инструкции](../docs/DEPLOYMENT.md).
