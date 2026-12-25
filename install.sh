#!/usr/bin/env bash
# One public entry point for the standalone Docker installation and maintenance.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
case "${1:-}" in
    backup|restore|update)
        command=$1; shift
        exec bash "$root/deploy/selfhost/$command.sh" "$@"
        ;;
    ""|--prepare-images|--offline)
        exec bash "$root/deploy/selfhost/install.sh" "$@"
        ;;
    -h|--help)
        printf '%s\n' 'Использование:' \
            '  bash install.sh                        Установка' \
            '  bash install.sh --prepare-images       Подготовить образы' \
            '  bash install.sh --offline              Установка без сети' \
            '  bash install.sh backup /path/to/backup  Резервная копия' \
            '  bash install.sh restore /path/to/backup Восстановление в новый стек' \
            '  bash install.sh update /path/to/backup  Обновление с бэкапом'
        ;;
    *) printf '%s\n' 'Неизвестная команда. См. bash install.sh --help' >&2; exit 2 ;;
esac
