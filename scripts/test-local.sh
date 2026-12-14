#!/usr/bin/env bash
set -euo pipefail

if (( $# != 0 )); then
    echo "Использование: bash scripts/test-local.sh" >&2
    exit 2
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
compose_file="$PWD/docker-compose.test.yml"
umask 077
work_dir=$(mktemp -d /tmp/messenger-test.XXXXXXXX)
compose_started=false

cleanup() {
    local status=$?
    if "$compose_started" && ! "${compose[@]}" down --volumes; then
        echo "Не удалось удалить тестовый проект messenger-test-$run_id" >&2
        status=1
    fi
    rm -rf -- "$work_dir"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

read -r run_id db_password admin_password jwt_secret crypto_key < <(
    python3 -I -S -c 'from secrets import token_hex; print(token_hex(12), "test_" + token_hex(24), "test_" + token_hex(24), "test_" + token_hex(32), token_hex(32))'
)

# Передаём Docker только исходники Python, конфигурацию pytest и списки зависимостей.
mkdir -- "$work_dir/context" "$work_dir/docker"
find app tests -type f -name '*.py' -exec cp --parents -- '{}' "$work_dir/context" +
cp -- pytest.ini requirements.txt requirements-test.txt "$work_dir/context/"

compose=(
    env -i "PATH=$PATH" "DOCKER_CONFIG=$work_dir/docker"
    "MESSENGER_TEST_CONTEXT=$work_dir/context"
    "MESSENGER_TEST_RUN_ID=$run_id"
    "MESSENGER_TEST_DB_PASSWORD=$db_password"
    "MESSENGER_TEST_ADMIN_PASSWORD=$admin_password"
    "MESSENGER_TEST_JWT_SECRET=$jwt_secret"
    "MESSENGER_TEST_CRYPTO_KEY=$crypto_key"
    docker --host unix:///var/run/docker.sock compose
    --env-file /dev/null --project-directory "$work_dir"
    --project-name "messenger-test-$run_id" --file "$compose_file"
)

compose_started=true
"${compose[@]}" up --build --abort-on-container-exit --exit-code-from suite
