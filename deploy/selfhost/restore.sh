#!/usr/bin/env bash
# Restore only into a new standalone Compose project; never overwrite a stack.
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 1 && "$1" = /* ]] || fail 'Использование: bash install.sh restore /absolute/path/to/backup'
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
for volume in db_data pg_data redis_data pg19_data redis8_data media_data; do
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
for image in messenger-postgres:19.0-r1 messenger-redis:8.12.2-r1 "$MESSENGER_PROJECT-api:local" "$MESSENGER_PROJECT-web:local"; do
    docker image inspect "$image" >/dev/null 2>&1 || fail "Нет образа $image; загрузите совместимые образы"
done
# Preserve the database and encryption key, but default to local HTTP and
# disabled outbound integrations. A restored copy must not replay old events
# or start contacting the original installation's recipients.
bind=127.0.0.1
port=${MESSENGER_PORT:-8080}
[[ "$port" =~ ^[0-9]{1,5}$ ]] && (( 10#$port >= 1 && 10#$port <= 65535 )) || fail 'Недопустимый порт'
umask 077
(set -o noclobber; { grep -vE '^[[:space:]]*(export[[:space:]]+)?(MESSENGER_BIND|MESSENGER_PORT|COOKIE_SECURE|OUTGOING_WEBHOOK_ALLOWED_HOSTS|TOTP_ENROLLMENT_ENABLED|RICH_V1_WRITE_ENABLED|GIPHY_SEARCH_ENABLED)[[:space:]]*=' "$source_dir/installation.env"; printf 'MESSENGER_BIND=%s\nMESSENGER_PORT=%s\nCOOKIE_SECURE=false\nTOTP_ENROLLMENT_ENABLED=false\nRICH_V1_WRITE_ENABLED=false\nGIPHY_SEARCH_ENABLED=false\nOUTGOING_WEBHOOK_ALLOWED_HOSTS=\n' "$bind" "$port"; } > "$env_file") || fail 'Не удалось создать файл установки'
unset MESSENGER_BIND MESSENGER_PORT
"${compose[@]}" config -q
"${compose[@]}" up -d --wait --no-build --pull never db redis
"${compose[@]}" exec -T db pg_restore --exit-on-error --single-transaction --no-owner --no-acl -U messenger -d messenger < "$source_dir/database.dump"
# Revoke only credentials in the newly restored database, before API startup.
# Match old session behavior: history and configuration survive, credentials
# from the original instance cannot authenticate to the copy and queued
# external deliveries are permanently cancelled. Table guards tolerate old
# compatible schemas; any SQL failure stops restore before exposing the API.
"${compose[@]}" exec -T db psql -v ON_ERROR_STOP=1 -U messenger -d messenger <<'SQL'
BEGIN;
DO $$
BEGIN
    -- Never resurrect a previously redeemed login ticket or backup code from
    -- an older snapshot. Keep the enrolled factor and replay counter.
    IF to_regclass('public.totp_pending') IS NOT NULL THEN
        DELETE FROM public.totp_pending;
    END IF;
    IF to_regclass('public.totp_login_tickets') IS NOT NULL THEN
        DELETE FROM public.totp_login_tickets;
    END IF;
    IF to_regclass('public.totp_backup_codes') IS NOT NULL THEN
        DELETE FROM public.totp_backup_codes;
    END IF;
    IF to_regclass('public.user_totp') IS NOT NULL THEN
        -- A snapshot can predate an accepted current-window TOTP. Close
        -- the entire ±1 validity window on the restored copy (wait for a
        -- new code) instead of resurrecting a recently accepted counter.
        UPDATE public.user_totp SET last_step = GREATEST(last_step,
            floor(extract(epoch FROM clock_timestamp()) / 30)::bigint + 1);
    END IF;
    -- A restored copy never accepts any source session, even if stale Redis state
    -- is accidentally supplied later. Old revisions may lack this durable floor.
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public'
               AND table_name='users' AND column_name='factor_session_epoch') THEN
        UPDATE public.users SET factor_session_epoch = factor_session_epoch + 1;
    END IF;
    IF to_regclass('public.recovery_codes') IS NOT NULL THEN
        DELETE FROM public.recovery_codes;
    END IF;
    IF to_regclass('public.bot_tokens') IS NOT NULL THEN
        UPDATE public.bot_tokens SET revoked_at=now() WHERE revoked_at IS NULL;
    END IF;
    IF to_regclass('public.incoming_webhooks') IS NOT NULL THEN
        UPDATE public.incoming_webhooks SET revoked_at=now() WHERE revoked_at IS NULL;
    END IF;
    IF to_regclass('public.outgoing_webhooks') IS NOT NULL THEN
        UPDATE public.outgoing_webhooks SET revoked_at=now() WHERE revoked_at IS NULL;
    END IF;
    IF to_regclass('public.outgoing_deliveries') IS NOT NULL THEN
        UPDATE public.outgoing_deliveries SET state='cancelled', next_attempt_at=now()
        WHERE state IN ('pending', 'sending');
    END IF;
END $$;
COMMIT;
SQL

run_app python -m app.scripts.selfhost_state restore-media < "$source_dir/media.tar.gz"
run_app python -m app.scripts.selfhost_state restore-redis < "$source_dir/redis.json"
# Check the actual restored database revision, encryption key and media volume.
run_app python -m app.scripts.check_ready
"${compose[@]}" up -d --wait --no-build --pull never app web
check_stack_ready
printf 'Восстановление завершено: http://127.0.0.1:%s\n' "$port"
printf 'Машинные токены и вебхуки отозваны; исходящие доставки выключены. Выдайте новые ключи при необходимости.\n'
