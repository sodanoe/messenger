#!/usr/bin/env bash
# Consistent offline backup of the standalone stack. Brief maintenance downtime.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
keep_stopped=false
if [[ ${1:-} == --keep-stopped ]]; then keep_stopped=true; shift; fi
[[ $# == 1 ]] || fail 'Использование: bash install.sh backup [--keep-stopped] /absolute/path/to/new-backup-directory'
[[ "$1" = /* ]] || fail 'Укажите абсолютный путь'
target=$(realpath -m -- "$1")
outside_checkout "$target"
[[ ! -e "$target" && ! -L "$target" ]] || fail 'Бэкап с таким именем уже существует'
[[ -f "$env_file" && ! -L "$env_file" ]] || fail 'Не найден файл установки'
check_docker
guard_legacy_engines
"${compose[@]}" config -q
# A running, healthy installation is mandatory; don't start a stopped stack.
running=$("${compose[@]}" ps --status running --services)
for service in db redis app web; do
    grep -Fxq "$service" <<< "$running" || fail "Сервис $service не запущен"
done
check_stack_ready
run_app python -m app.scripts.check_ready
umask 077
tmp=$(mktemp -d "$(dirname -- "$target")/.messenger-backup.XXXXXXXX")
stopped=false
cleanup() {
    local code=$?
    trap - EXIT
    if [[ "$stopped" == true ]]; then
        if ! "${compose[@]}" start app web || ! check_stack_ready; then
            printf 'Внимание: не удалось подтвердить возобновление работы стека.\n' >&2
            code=1
        fi
    fi
    [[ -d "$tmp" ]] && rm -rf -- "$tmp"
    exit "$code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Freeze writes before the DB and corresponding media are collected.
stopped=true
"${compose[@]}" stop web app
install -m 600 -- "$env_file" "$tmp/installation.env"
{
    printf 'created_utc=%s\n' "$(date -u +%FT%TZ)"
    printf 'source_project=%s\n' "$MESSENGER_PROJECT"
    printf 'api_image=%s\n' "$(docker inspect --format '{{.Image}}' "$("${compose[@]}" ps -aq app)")"
    printf 'web_image=%s\n' "$(docker inspect --format '{{.Image}}' "$("${compose[@]}" ps -aq web)")"
    printf 'schema_revision=%s\n' "$("${compose[@]}" exec -T db psql -U messenger -d messenger -Atc 'SELECT version_num FROM alembic_version')"
} > "$tmp/metadata.txt"
"${compose[@]}" exec -T db pg_dump -Fc -U messenger -d messenger > "$tmp/database.dump"
"${compose[@]}" exec -T db pg_restore --list < "$tmp/database.dump" >/dev/null
run_app python -m app.scripts.selfhost_state export-media > "$tmp/media.tar.gz"
run_app python -m app.scripts.selfhost_state export-redis > "$tmp/redis.json"
(cd "$tmp" && sha256sum -- "${files[@]}" > SHA256SUMS)
mv -T --no-clobber -- "$tmp" "$target"
[[ ! -e "$tmp" ]] || fail 'Не удалось опубликовать бэкап: путь уже существует'
printf 'Бэкап создан: %s\n' "$target"
if [[ "$keep_stopped" == true ]]; then
    stopped=false
    printf 'API и SPA оставлены остановленными для обновления.\n'
fi
