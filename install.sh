#!/usr/bin/env bash
# Installs a separate self-hosted stack; never touches the legacy VPS compose.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

fail() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }
mode=${1:-}
[[ $# -le 1 ]] || fail "Использование: bash install.sh [--prepare-images|--offline]"
case "$mode" in
    ""|--prepare-images|--offline) ;;
    *) fail "Использование: bash install.sh [--prepare-images|--offline]" ;;
esac
command -v docker >/dev/null || fail 'Установите Docker Engine'
if docker compose version >/dev/null 2>&1; then
    compose=(docker compose)
else
    fail 'Установите Docker Compose v2 (docker compose version)'
fi
docker info >/dev/null 2>&1 || fail 'Нет доступа к Docker Engine'
command -v openssl >/dev/null || fail 'Установите openssl'
command -v curl >/dev/null || fail 'Установите curl'

# Use a dedicated env file, with secrets preserved on every subsequent run.
# An optional alternate file allows an independent test installation.
env_file=${MESSENGER_ENV_FILE:-.env.selfhost}
if [[ ! -e "$env_file" ]]; then
    umask 077
    db_password=$(openssl rand -hex 32)
    jwt_secret=$(openssl rand -hex 32)
    crypto_key=$(openssl rand -hex 32)
    (set -o noclobber; cat > "$env_file" <<ENV
POSTGRES_PASSWORD=$db_password
JWT_SECRET=$jwt_secret
CRYPTO_KEY=$crypto_key
ADMIN_USERNAME=admin
COOKIE_SECURE=false
MESSENGER_BIND=127.0.0.1
MESSENGER_PORT=8080
ENV
    ) || fail "Не удалось безопасно создать $env_file"
    unset db_password jwt_secret crypto_key
fi
[[ -f "$env_file" && ! -L "$env_file" ]] || fail 'Ожидается обычный env-файл'
# Environment secrets must not override the persisted installation keys.
unset POSTGRES_PASSWORD JWT_SECRET CRYPTO_KEY ADMIN_USERNAME COOKIE_SECURE
# Do not source env files as shell code or print Compose's interpolated config.
export VITE_BUILD_SHA
VITE_BUILD_SHA=$(git rev-parse --short=12 HEAD 2>/dev/null || printf unknown)
export MESSENGER_PROJECT=${MESSENGER_PROJECT:-messenger-selfhost}
compose+=(--project-name "$MESSENGER_PROJECT" --env-file "$env_file" -f compose.selfhost.yml)
"${compose[@]}" config -q
if [[ "$mode" != --offline ]]; then
    "${compose[@]}" build app web
    "${compose[@]}" pull --policy missing db redis
fi
images=(postgres:16-alpine redis:7-alpine "$MESSENGER_PROJECT-api:local" "$MESSENGER_PROJECT-web:local")
for image in "${images[@]}"; do
    docker image inspect "$image" >/dev/null 2>&1 || fail "Нет образа $image; подготовьте его на машине с интернетом"
done
if [[ "$mode" == --prepare-images ]]; then
    printf 'Образы готовы: docker save %s | gzip > messenger-images.tar.gz\n' "${images[*]}"
    exit 0
fi
"${compose[@]}" up -d --wait --no-build --pull never db redis

# Bootstrap prompts only for a new empty database, and never resets an admin.
# ADMIN_PASSWORD can be supplied as an environment variable for unattended runs.
if [[ -n ${ADMIN_PASSWORD:-} ]]; then
    "${compose[@]}" run --rm --no-deps --pull never -T -e ADMIN_PASSWORD app python -m app.scripts.bootstrap_db
else
    "${compose[@]}" run --rm --no-deps --pull never app python -m app.scripts.bootstrap_db
fi
"${compose[@]}" up -d --wait --no-build --pull never app web
# Port lookup derives the actual published address without reading secrets.
address=$("${compose[@]}" port web 80)
if [[ "$address" == 0.0.0.0:* ]]; then address="127.0.0.1:${address##*:}"; fi
bash deploy/check-ready.sh "http://$address"
printf 'Messenger готов: http://%s\n' "$address"
