#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
out="$(mktemp -d)"
trap 'rm -rf -- "$out"' EXIT
bash scripts/build_feeds.sh "$out" "" --aggregates

# Exercise the same generation step on real generated XML without Gist credentials.
python scripts/publish_guard.py --seal "$out"
python scripts/push_gist.py --feed overseas --file "$out/overseas.xml" --dry-run
python scripts/push_gist.py --feed ithome --file "$out/ithome.xml" --dry-run
