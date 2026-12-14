# Деплой

Зафиксирован существующий процесс по контракту владельца. Он не менялся этой задачей. Запускать деплой может только владелец вручную; агентам запрещено вызывать webhook или менять внешние серверные скрипты. Адреса и секреты здесь не приводятся.

1. Владелец вручную отправляет HTTP POST webhook с `target` `backend|frontend|all|tests` и заголовком `X-Deploy-Token`.
2. Внешний, не входящий в репозиторий `~/messenger-src/server_deploy.sh` выполняет `git pull origin master` в `/home/nogin/messenger-src/git`. Данные и `.env` находятся в `/home/nogin/messenger`; секреты не читать и не копировать.
3. Backend собирается как `messenger-backend:latest` из корня. Используется `docker-compose.prod.yml`, сервис `app`; `docker compose --project-directory` указывает на каталог данных.
4. После запуска `app` скрипт выполняет `alembic upgrade head`, HTTP `/docs` на localhost:8000 и существующий smoke `pytest tests/` с `BASE_URL`, `ADMIN_PASSWORD`, `REDIS_URL`.
5. `frontend/Dockerfile` собирает `messenger-react:latest` с артефактами в `/build/.`; скрипт копирует их в `/var/www/react` и перезагружает nginx.

Для P0-07 владелец вручную заменяет только вызов smoke из шага 4 до слияния кандидата. Команда и порядок согласованного перехода описаны в [docs/TESTING.md](TESTING.md#ручной-переход-на-production-smoke).

Известное ограничение процесса: скрипт предупреждает при сбое миграций, healthcheck и тестов, но может продолжить и сообщить успех. Автоматически исправлять это нельзя; требуется отдельный согласованный проект улучшения. Этот документ фиксирует контракт, а не подтверждает работоспособность: этапы выпуска в рамках аудита не запускались.

Сохранять Compose service names, Dockerfile, frontend output path, переменные окружения, миграции, HTTP-контракты и smoke. Не делать push/merge/deploy; не трогать production DB, Redis, volumes, Nginx и реальные данные. При необходимости менять контракт — остановиться и представить владельцу план.
