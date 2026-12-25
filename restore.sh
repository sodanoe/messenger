#!/usr/bin/env bash
# Restore only into a new standalone Compose project; never overwrite a stack.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/deploy/selfhost-common.sh"
[[ $# == 1 && "$1" = /* ]] || fail 'Использование: bash restore.sh /absolute/path/to/backup'
source_dir=$(realpath -- "$1")
outside_checkout "$source_dir"
[[ ! -e "$env_file" && ! -L "$env_file" ]] || fail 'Файл установки уже существует; выберите новый стек и env-файл'
check_docker
for file in "${files[@]}" SHA256SUMS; do
    [[ -f "$source_dir/$file" && ! -L "$source_dir/$file" ]] || fail "Неполный бэкап: $file"
done
(cd "$source_dir" && sha256sum -- "${files[@]}" | cmp -s - SHA256SUMS) || fail 'Контрольные суммы бэкапа не совпадают'
# Never restore over ANY existing project containers, volumes or networks.
for kind in container volume network; do
    if [[ "$kind" == container ]]; then
        existing=$(docker container ls -a -q --filter "label=com.docker.compose.project=$MESSENGER_PROJECT")
    else
        existing=$(docker "$kind" ls -q --filter "label=com.docker.compose.project=$MESSENGER_PROJECT")
    fi
    [[ -z "$existing" ]] || fail "Проект $MESSENGER_PROJECT уже существует; восстановление отменено"
done
# Reject exact resource names too, even if a manually-created resource lacks Compose labels.
for volume in db_data redis_data media_data; do
    if docker volume inspect "${MESSENGER_PROJECT}_$volume" >/dev/null 2>&1; then
        fail "Том ${MESSENGER_PROJECT}_$volume уже существует"
    fi
done
if docker network inspect "${MESSENGER_PROJECT}_default" >/dev/null 2>&1; then
    fail 'Сеть проекта уже существует'
fi
for service in db redis app web; do
    if docker container inspect "${MESSENGER_PROJECT}-$service-1" >/dev/null 2>&1; then
        fail 'Контейнер проекта уже существует'
    fi
done
# Require local images, just as offline install does. No pull or build on restore.
for image in postgres:16-alpine redis:7-alpine "$MESSENGER_PROJECT-api:local" "$MESSENGER_PROJECT-web:local"; do
    docker image inspect "$image" >/dev/null 2>&1 || fail "Нет образа $image; загрузите совместимые образы"
done
# Preserve database and signing/encryption keys, but default to local HTTP until
# the operator explicitly configures TLS and a suitable port on this host.
bind=127.0.0.1
port=${MESSENGER_PORT:-8080}
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port <= 65535 )) || fail 'Недопустимый порт'
umask 077
(set -o noclobber; { grep -vE '^(MESSENGER_BIND|MESSENGER_PORT|COOKIE_SECURE)=' "$source_dir/installation.env"; printf 'MESSENGER_BIND=%s\nMESSENGER_PORT=%s\nCOOKIE_SECURE=false\n' "$bind" "$port"; } > "$env_file") || fail 'Не удалось создать файл установки'
unset MESSENGER_BIND MESSENGER_PORT
"${compose[@]}" config -q
"${compose[@]}" up -d --wait --no-build --pull never db redis
"${compose[@]}" exec -T db pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U messenger -d messenger < "$source_dir/database.dump"
run_app python -m app.scripts.selfhost_state restore-media < "$source_dir/media.tar.gz"
run_app python -m app.scripts.selfhost_state restore-redis < "$source_dir/redis.json"
# Check the actual restored database revision, encryption key and media volume.
run_app python -m app.scripts.check_ready
"${compose[@]}" up -d --wait --no-build --pull never app web
check_stack_ready
printf 'Восстановление завершено: http://127.0.0.1:%s\n' "$port"
