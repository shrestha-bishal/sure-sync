#!/bin/sh
set -eu

data_path="${DATA_PATH:-/app/data}"
for file in /app/.env /app/config.yml "$data_path/sure-sync.db"; do
    if [ -f "$file" ]; then
        chmod 600 "$file"
    fi
done

exec "$@"
