#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
compose=(docker compose -f docker-compose.rsshub.yml)
for attempt in 1 2; do
    if timeout --kill-after=5s 90s "${compose[@]}" pull rsshub; then
        "${compose[@]}" up -d --pull never rsshub
        curl --retry 20 --retry-delay 3 --retry-all-errors --retry-max-time 100 --max-time 5 --fail --silent --output /dev/null http://127.0.0.1:1200/healthz
        exit
    fi
    printf 'RSSHub image pull attempt %s failed.\n' "$attempt" >&2
    if [[ "$attempt" == 1 ]]; then sleep 5; fi
done
exit 1
