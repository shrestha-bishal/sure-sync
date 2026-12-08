#!/bin/sh
set -eu

data_path="${DATA_PATH:-/app/data}"
puid="${PUID:-1000}"
pgid="${PGID:-1000}"

case "$puid" in
    ''|*[!0-9]*)
        echo "PUID must be numeric" >&2
        exit 1
        ;;
esac
case "$pgid" in
    ''|*[!0-9]*)
        echo "PGID must be numeric" >&2
        exit 1
        ;;
esac

mkdir -p /app/consume "$data_path"
mkdir -p /app/consume/processed /app/consume/failed

config_directory="$(dirname /app/config.yml)"
mkdir -p "$config_directory"
if [ ! -f /app/config.yml ]; then
    printf "accounts: []\n" > /app/config.yml
fi

for file in /app/.env /app/config.yml "$data_path/sure-sync.db"; do
    if [ -f "$file" ]; then
        chmod 600 "$file"
        chown "$puid:$pgid" "$file"
    fi
done

if [ "$puid" != "0" ] || [ "$pgid" != "0" ]; then
    chown "$puid:$pgid" /app
    for directory in /app/consume "$data_path" /app/config.yml; do
        if [ -e "$directory" ]; then
            chown -R "$puid:$pgid" "$directory"
        fi
    done
    exec gosu "$puid:$pgid" "$@"
fi

exec "$@"
