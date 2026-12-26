#!/usr/bin/env bash
# Update an existing standalone stack from the current checkout, with a durable
# pre-migration backup. Failure after migration intentionally leaves API stopped.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 1 && "$1" = /* ]] || fail 'Использование: bash install.sh update /absolute/path/to/new-backup-directory'
backup_dir=$(realpath -m -- "$1")
outside_checkout "$backup_dir"
[[ ! -e "$backup_dir" && ! -L "$backup_dir" ]] || fail 'Бэкап с таким именем уже существует'
[[ -f "$env_file" && ! -L "$env_file" ]] || fail 'Не найден файл установки'
check_docker
guard_legacy_engines
"${compose[@]}" config -q
check_stack_ready
# Build under a separate image tag while the old service continues running.
# --prepare-images never creates containers/volumes for the candidate project.
candidate="${MESSENGER_PROJECT}-candidate-$(openssl rand -hex 6)"
cleanup() {
    local code=$?
    trap - EXIT
    docker image rm "$candidate-api:local" "$candidate-web:local" >/dev/null 2>&1 || true
    exit "$code"
}
trap cleanup EXIT
MESSENGER_PROJECT="$candidate" MESSENGER_ENV_FILE="$env_file" bash install.sh --prepare-images
# Preserve the old image IDs before replacing the local tags. Store the tags
# beside the backup checksum in the operator's terminal, not in the repo.
old_api=$(docker inspect --format '{{.Image}}' "$("${compose[@]}" ps -q app)")
old_web=$(docker inspect --format '{{.Image}}' "$("${compose[@]}" ps -q web)")
rollback_tag="pre-update-$(date -u +%Y%m%d%H%M%S)-$(openssl rand -hex 3)"
docker tag "$old_api" "$MESSENGER_PROJECT-api:$rollback_tag"
docker tag "$old_web" "$MESSENGER_PROJECT-web:$rollback_tag"
# No gap for new writes between the backup and migrations.
MESSENGER_ENV_FILE="$env_file" bash install.sh backup --keep-stopped "$backup_dir"
printf 'Старые образы сохранены с тегом %s. Бэкап: %s\n' "$rollback_tag" "$backup_dir"
# Do not auto-restart the old app after any migration attempt. A failed schema
# migration needs diagnosis or restore into a fresh isolated stack.
failed_update() {
    "${compose[@]}" stop web app >/dev/null 2>&1 || true
    printf 'Обновление не подтверждено. Не запускайте старый API поверх потенциально изменённой схемы. Бэкап: %s; старые образы: %s\n' "$backup_dir" "$rollback_tag" >&2
}
trap failed_update ERR
docker tag "$candidate-api:local" "$MESSENGER_PROJECT-api:local"
docker tag "$candidate-web:local" "$MESSENGER_PROJECT-web:local"
run_app python -m alembic upgrade head
run_app python -m app.scripts.check_ready
"${compose[@]}" up -d --wait --no-build --pull never app web
check_stack_ready
trap - ERR
printf 'Обновление подтверждено. Бэкап: %s\n' "$backup_dir"
