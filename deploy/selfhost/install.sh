#!/usr/bin/env bash
# Installs a separate self-hosted stack; never touches the legacy VPS compose.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
mode=${1:-}
[[ $# -le 1 ]] || fail "Использование: bash install.sh [--prepare-images|--offline]"
case "$mode" in
    ""|--prepare-images|--offline) ;;
    *) fail "Использование: bash install.sh [--prepare-images|--offline]" ;;
esac
check_docker
guard_legacy_engines
command -v openssl >/dev/null || fail 'Установите openssl'

# Use a dedicated env file, with secrets preserved on every subsequent run.
# An optional alternate file allows an independent test installation.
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
TOTP_ENROLLMENT_ENABLED=false
RICH_V1_WRITE_ENABLED=false
GIPHY_SEARCH_ENABLED=false
MESSAGE_WRITE_LIMIT_PER_MINUTE=300
OUTGOING_WEBHOOK_ALLOWED_HOSTS=
COOKIE_SECURE=false
MESSENGER_BIND=127.0.0.1
MESSENGER_PORT=8080
ENV
    ) || fail "Не удалось безопасно создать $env_file"
    unset db_password jwt_secret crypto_key
fi
[[ -f "$env_file" && ! -L "$env_file" ]] || fail 'Ожидается обычный env-файл'
# Do not source env files as shell code or print Compose's interpolated config.
export VITE_BUILD_SHA
VITE_BUILD_SHA=$(git rev-parse --short=12 HEAD 2>/dev/null || printf unknown)
"${compose[@]}" config -q
if [[ "$mode" != --offline ]]; then
    "${compose[@]}" build app web
    bash deploy/engines/build.sh --if-missing
fi
images=(messenger-postgres:19.0-r1 messenger-redis:8.12.2-r1 "$MESSENGER_PROJECT-api:local" "$MESSENGER_PROJECT-web:local")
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
address=$(web_address)
if [[ "$address" == 0.0.0.0:* ]]; then address="127.0.0.1:${address##*:}"; fi
check_stack_ready
printf 'Messenger готов: http://%s\n' "$address"
