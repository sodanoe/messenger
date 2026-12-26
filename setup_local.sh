#!/usr/bin/env bash
# Локальная установка с отдельными PostgreSQL и Redis. Не для сервера.
set -euo pipefail
cd "$(dirname "$0")"
command -v python3 >/dev/null
case "${1:-}" in
  "") docker compose version >/dev/null ;;
  --existing-services) ;;
  *) echo "Использование: bash setup_local.sh [--existing-services]" >&2; exit 2 ;;
esac
python3 - <<'PY'
import os
import secrets
from pathlib import Path
import sys

if sys.version_info < (3,12):
    raise SystemExit("Используйте Python 3.12 или новее")
env = Path(".env")
if not env.exists():
    data = Path(".env.example").read_text()
    for key in ("DB_PASSWORD","JWT_SECRET","CRYPTO_KEY"):
        data=data.replace("REPLACE_"+key, secrets.token_hex(32))
    with open(os.open(env,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f:
        f.write(data)
if "REPLACE_" in env.read_text():
    raise SystemExit("Заполните .env или сохраните его копию и запустите скрипт без .env")
PY
if [[ "${1:-}" != --existing-services ]]; then
    docker info >/dev/null
    project=$(docker compose -f docker-compose.yml config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["name"])')
    [[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ ]]
    for volume in pg_data db_data redis_data; do
        if docker volume inspect "${project}_$volume" >/dev/null 2>&1; then
            echo "Обнаружен старый том ${project}_$volume. Не удаляйте его: сделайте логический бэкап старой версией и перенесите в новый проект PostgreSQL 19/Redis 8; старые сервисы можно подключить явно через --existing-services." >&2
            exit 1
        fi
        found=$(docker volume ls -q --filter "label=com.docker.compose.project=$project" --filter "label=com.docker.compose.volume=$volume")
        [[ -z "$found" ]] || { echo "Обнаружен старый том проекта $project. Сначала сделайте логический бэкап и перенос в новый проект." >&2; exit 1; }
    done
fi
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m app.scripts.fetch_api_docs
.venv/bin/python - <<'PY'
from urllib.parse import urlparse
from app.core.config import settings
for url in (settings.DATABASE_URL,settings.REDIS_URL):
    if urlparse(url).hostname not in ("localhost","127.0.0.1","::1"):
        raise SystemExit("Для локального запуска нужны отдельные БД и Redis на localhost")
if settings.COOKIE_SECURE:
    raise SystemExit("Для локального HTTP укажите COOKIE_SECURE=false в .env")
PY
if [[ "${1:-}" != --existing-services ]]; then
    bash deploy/engines/build.sh --if-missing
    docker compose -f docker-compose.yml up -d --wait --pull never db redis
fi
.venv/bin/python -m app.scripts.bootstrap_db
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload --reload-dir app
