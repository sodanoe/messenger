# Shared backup/restore helpers, sourced from this repository's scripts.
set -euo pipefail
fail() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
cd -- "$root"
export MESSENGER_PROJECT=${MESSENGER_PROJECT:-messenger-selfhost}
[[ "$MESSENGER_PROJECT" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || fail 'Недопустимое имя проекта'
env_file=${MESSENGER_ENV_FILE:-.env.selfhost}
# The private persisted configuration is authoritative.
unset POSTGRES_PASSWORD JWT_SECRET CRYPTO_KEY ADMIN_USERNAME COOKIE_SECURE MESSAGE_WRITE_LIMIT_PER_MINUTE OUTGOING_WEBHOOK_ALLOWED_HOSTS TOTP_ENROLLMENT_ENABLED RICH_V1_WRITE_ENABLED GIPHY_SEARCH_ENABLED
compose=(docker compose --project-name "$MESSENGER_PROJECT" --env-file "$env_file" -f deploy/selfhost/compose.yml)
files=(installation.env database.dump media.tar.gz redis.json metadata.txt)

check_docker() {
    command -v curl >/dev/null || fail 'Установите curl'
    docker compose version >/dev/null 2>&1 || fail 'Нужен Docker Compose v2'
    docker info >/dev/null 2>&1 || fail 'Нет доступа к Docker Engine'
}


guard_legacy_engines() {
    # Old volumes must never silently open as empty new-major databases.
    # Preserve them and use the old release's backup into a NEW project.
    local volume found
    for volume in db_data pg_data redis_data; do
        if docker volume inspect "${MESSENGER_PROJECT}_$volume" >/dev/null 2>&1; then
            fail "Обнаружен старый том ${MESSENGER_PROJECT}_$volume. Не удаляйте его: сделайте бэкап старой версией и восстановите в новом проекте PostgreSQL 19/Redis 8."
        fi
        found=$(docker volume ls -q --filter "label=com.docker.compose.project=$MESSENGER_PROJECT" --filter "label=com.docker.compose.volume=$volume") || fail 'Не удалось проверить существующие тома'
        [[ -z "$found" ]] || fail "Обнаружен старый том проекта $MESSENGER_PROJECT. Используйте бэкап старой версией и восстановление в новом проекте."
    done
}

web_address() {
    # Old installations still publish container port 80 until the update
    # recreates web. Both versions keep the same external listening port.
    local address
    address=$("${compose[@]}" port web 8080 2>/dev/null) || address=""
    if [[ -z "$address" ]]; then address=$("${compose[@]}" port web 80); fi
    printf '%s\n' "$address"
}

check_stack_ready() {
    local address
    address=$(web_address)
    if [[ "$address" == 0.0.0.0:* ]]; then address="127.0.0.1:${address##*:}"; fi
    READY_ATTEMPTS=40 bash deploy/check-ready.sh "http://$address"
}

run_app() {
    "${compose[@]}" run --rm --no-deps --pull never -T app "$@"
}

outside_checkout() {
    [[ "$1" != "$root" && "$1" != "$root/"* ]] || fail 'Храните бэкапы вне Git-репозитория'
}
